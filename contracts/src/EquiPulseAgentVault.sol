// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {EquiPulsePolicyRegistry} from "./EquiPulsePolicyRegistry.sol";
import {B20TestEquity} from "./B20TestEquity.sol";
import {EquiPulseNavOracle} from "./EquiPulseNavOracle.sol";

/// @title EquiPulseAgentVault
/// @notice Multiplier-Aware Autonomous Research-to-Portfolio Rebalancing Vault for Base B20 Tokenized Stocks.
///         - Computes true multiplier-adjusted NAV (`rawBalance * multiplier / 1e18 * navPrice / 1e8`),
///           preventing share dilution or price distortion across stock splits and dividend multiplier updates.
///         - Enforces PolicyRegistry Non-US compliance on deposits, withdrawals, and vault share transfers.
///         - Verifies EIP-712 signed `ResearchAttestation` payloads from the authorized autonomous Research Agent
///           with nonce replay protection, deadline, max single-asset concentration, max rebalance turnover,
///           NAV staleness circuit breaker, and multiplier-jump sanity guard.
contract EquiPulseAgentVault {
    struct ResearchAttestation {
        uint256 nonce;
        uint256 deadline;
        bytes32 thesisHash;
        uint16[] targetWeightsBps;
        uint256 expectedTotalNavUsd8;
    }

    // ERC-20 Vault Share Metadata
    string public constant name = "EquiPulse B20 Agent Vault";
    string public constant symbol = "eqB20";
    uint8 public constant decimals = 18;

    uint256 public constant BPS_DENOMINATOR = 10_000;
    uint256 public constant MULTIPLIER_PRECISION = 1e18;
    uint256 public constant USD8_TO_SHARE18 = 1e10;
    uint256 private constant SECP256K1_HALF_N =
        0x7FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF5D576E7357A4501DDFE92F46681B20A0;

    // EIP-712 Constants
    bytes32 public constant EIP712_DOMAIN_TYPEHASH =
        keccak256("EIP712Domain(string name,string version,uint256 chainId,address verifyingContract)");
    bytes32 public constant RESEARCH_ATTESTATION_TYPEHASH = keccak256(
        "ResearchAttestation(uint256 nonce,uint256 deadline,bytes32 thesisHash,uint16[] targetWeightsBps,uint256 expectedTotalNavUsd8)"
    );

    bytes32 public constant REASON_STALE_NAV = keccak256("STALE_NAV");
    bytes32 public constant REASON_MULTIPLIER_JUMP = keccak256("MULTIPLIER_JUMP");

    // Core Infrastructure
    address public owner;
    address public researchAgent;
    address public settlementPool;
    EquiPulsePolicyRegistry public immutable policyRegistry;
    EquiPulseNavOracle public immutable navOracle;

    // Basket State
    address[] public basket;
    mapping(address => bool) public isBasketAsset;
    mapping(address => uint256) public lastSyncedMultiplier;

    // Deterministic Risk Guardrails
    uint16 public maxConcentrationBps;     // e.g. 4000 (40%)
    uint16 public maxTurnoverBps;          // e.g. 2500 (25%)
    uint16 public maxNavSlippageBps;       // e.g. 200  (2%)
    uint256 public maxMultiplierJumpBps;   // e.g. 25000 (2.5x jump guard before governance confirmation)

    // Operational State
    uint256 public agentNonce;
    bool public circuitBreakerTripped;
    bytes32 public lastThesisHash;
    uint256 public lastRebalanceAt;

    // ERC-20 Share State
    uint256 public totalSupply;
    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    uint256 private _locked = 1;

    // Audit Events
    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event DepositNormalized(
        address indexed user,
        address indexed token,
        uint256 rawAmount,
        uint256 effectiveAmount,
        uint256 navUsdAdded8,
        uint256 sharesMinted,
        uint256 sharePriceUsd18
    );
    event WithdrawProportional(
        address indexed user,
        uint256 sharesBurned,
        uint256 navUsdRedeemed8,
        uint256 sharePriceUsd18
    );
    event AgentRebalanceExecuted(
        uint256 indexed nonce,
        address indexed agent,
        bytes32 indexed thesisHash,
        uint16[] targetWeightsBps,
        uint256 turnoverBps,
        uint256 preNavUsd8,
        uint256 postNavUsd8
    );
    event CorporateActionSynced(
        address indexed token,
        uint256 oldMultiplier,
        uint256 newMultiplier,
        uint256 preNavUsd8,
        uint256 postNavUsd8,
        uint256 sharePriceUsd18
    );
    event CircuitBreakerTripped(
        bytes32 indexed reasonCode,
        address indexed asset,
        uint256 observedValue,
        uint256 thresholdValue
    );
    event CircuitBreakerReset(address indexed by);
    event ResearchAgentUpdated(address indexed newAgent);
    event SettlementPoolUpdated(address indexed newPool);
    event GuardrailsUpdated(
        uint16 maxConcentrationBps,
        uint16 maxTurnoverBps,
        uint16 maxNavSlippageBps,
        uint256 maxMultiplierJumpBps
    );

    error OnlyOwner();
    error Reentrancy();
    error ZeroAddress();
    error InvalidBasket();
    error UnsupportedAsset(address token);
    error ZeroAmount();
    error CircuitBreakerActive();
    error ExpiredAttestation(uint256 deadline, uint256 currentTime);
    error InvalidNonce(uint256 expected, uint256 provided);
    error InvalidSignature();
    error InvalidWeightsLength();
    error WeightsMustSumTo10000(uint256 sum);
    error ConcentrationLimitExceeded(uint256 index, uint16 weightBps, uint16 maxBps);
    error TurnoverLimitExceeded(uint256 turnoverBps, uint16 maxTurnoverBps);
    error NavSlippageExceeded(uint256 actualNav, uint256 expectedNav);
    error MultiplierJumpExceedsGuard(address token, uint256 ratioBps, uint256 maxRatioBps);
    error EmptyVault();
    error NavConservationViolated(uint256 preNav, uint256 postNav);
    error InsufficientShares();
    error InsufficientAllowance();

    modifier onlyOwner() {
        if (msg.sender != owner) revert OnlyOwner();
        _;
    }

    modifier nonReentrant() {
        if (_locked != 1) revert Reentrancy();
        _locked = 2;
        _;
        _locked = 1;
    }

    modifier whenNotTripped() {
        if (circuitBreakerTripped) revert CircuitBreakerActive();
        _;
    }

    constructor(
        address _owner,
        address _policyRegistry,
        address _navOracle,
        address _researchAgent,
        address _settlementPool,
        address[] memory _basket,
        uint16 _maxConcentrationBps,
        uint16 _maxTurnoverBps
    ) {
        if (
            _owner == address(0) || _policyRegistry == address(0) || _navOracle == address(0)
                || _researchAgent == address(0) || _settlementPool == address(0)
        ) revert ZeroAddress();
        if (_basket.length < 2) revert InvalidBasket();

        owner = _owner;
        policyRegistry = EquiPulsePolicyRegistry(_policyRegistry);
        navOracle = EquiPulseNavOracle(_navOracle);
        researchAgent = _researchAgent;
        settlementPool = _settlementPool;

        maxConcentrationBps = _maxConcentrationBps;
        maxTurnoverBps = _maxTurnoverBps;
        maxNavSlippageBps = 200;       // 2% NAV drift bound between agent signing & inclusion
        maxMultiplierJumpBps = 25_000; // 2.5x jump guard (allows 2:1 splits + dividends; flags extreme jumps like 8:1)

        for (uint256 i = 0; i < _basket.length; i++) {
            address tok = _basket[i];
            if (tok == address(0) || isBasketAsset[tok]) revert InvalidBasket();
            isBasketAsset[tok] = true;
            basket.push(tok);
            lastSyncedMultiplier[tok] = B20TestEquity(tok).multiplier();
        }
    }

    // -------------------------------------------------------------------------
    // Governance & Configuration
    // -------------------------------------------------------------------------

    function setResearchAgent(address newAgent) external onlyOwner {
        if (newAgent == address(0)) revert ZeroAddress();
        researchAgent = newAgent;
        emit ResearchAgentUpdated(newAgent);
    }

    function setSettlementPool(address newPool) external onlyOwner {
        if (newPool == address(0)) revert ZeroAddress();
        settlementPool = newPool;
        emit SettlementPoolUpdated(newPool);
    }

    function setGuardrails(
        uint16 _maxConcentrationBps,
        uint16 _maxTurnoverBps,
        uint16 _maxNavSlippageBps,
        uint256 _maxMultiplierJumpBps
    ) external onlyOwner {
        maxConcentrationBps = _maxConcentrationBps;
        maxTurnoverBps = _maxTurnoverBps;
        maxNavSlippageBps = _maxNavSlippageBps;
        maxMultiplierJumpBps = _maxMultiplierJumpBps;
        emit GuardrailsUpdated(_maxConcentrationBps, _maxTurnoverBps, _maxNavSlippageBps, _maxMultiplierJumpBps);
    }

    /// @notice Resets the circuit breaker and acknowledges current multipliers (e.g. after verifying an 8:1 split).
    function resetCircuitBreaker() external onlyOwner {
        for (uint256 i = 0; i < basket.length; i++) {
            address tok = basket[i];
            lastSyncedMultiplier[tok] = B20TestEquity(tok).multiplier();
        }
        circuitBreakerTripped = false;
        emit CircuitBreakerReset(msg.sender);
    }

    // -------------------------------------------------------------------------
    // Valuation Views (Multiplier-Normalized)
    // -------------------------------------------------------------------------

    function basketLength() external view returns (uint256) {
        return basket.length;
    }

    function getBasket() external view returns (address[] memory) {
        return basket;
    }

    /// @notice Effective (multiplier-normalized) balance of a basket B20 token held by the vault.
    function assetEffectiveBalance(address token) public view returns (uint256) {
        return B20TestEquity(token).effectiveBalanceOf(address(this));
    }

    /// @notice Multiplier-adjusted USD value (8 decimals) of one basket asset.
    function assetValueUsd8(address token) public view returns (uint256) {
        (uint256 priceUsd8,,) = navOracle.getValidatedPrice(token);
        uint256 effBal = B20TestEquity(token).effectiveBalanceOf(address(this));
        return (effBal * priceUsd8) / 1e8;
    }

    /// @notice Total multiplier-normalized USD NAV (8 decimals) across all basket assets.
    function totalNavUsd8() public view returns (uint256 total) {
        uint256 len = basket.length;
        for (uint256 i = 0; i < len; i++) {
            total += assetValueUsd8(basket[i]);
        }
    }

    /// @notice Current NAV per vault share in 18-decimal USD ($1.00 = 1e18).
    function sharePriceUsd18() public view returns (uint256) {
        if (totalSupply == 0) return 1e18;
        return (totalNavUsd8() * 1e28) / totalSupply;
    }

    /// @notice Returns current asset weights in basis points (summing to ~10_000).
    function currentWeightsBps() external view returns (uint16[] memory weights, uint256 navUsd8) {
        uint256 len = basket.length;
        weights = new uint16[](len);
        navUsd8 = totalNavUsd8();
        if (navUsd8 == 0) return (weights, 0);
        for (uint256 i = 0; i < len; i++) {
            weights[i] = uint16((assetValueUsd8(basket[i]) * BPS_DENOMINATOR) / navUsd8);
        }
    }

    // -------------------------------------------------------------------------
    // Deposit & Proportional Basket Withdrawal
    // -------------------------------------------------------------------------

    /// @notice Deposits raw B20 tokens into the vault and mints multiplier-normalized shares with zero dilution.
    function deposit(address token, uint256 rawAmount)
        external
        nonReentrant
        whenNotTripped
        returns (uint256 sharesMinted)
    {
        policyRegistry.requireEligible(msg.sender);
        if (!isBasketAsset[token]) revert UnsupportedAsset(token);
        if (rawAmount == 0) revert ZeroAmount();

        // Ensure all basket feeds are valid & fresh and check multiplier guard on deposited asset
        uint256 preNav = totalNavUsd8();
        _requireMultiplierWithinGuard(token);

        (uint256 priceUsd8,,) = navOracle.getValidatedPrice(token);
        B20TestEquity equity = B20TestEquity(token);
        uint256 mult = equity.multiplier();

        uint256 effectiveAmount = (rawAmount * mult) / MULTIPLIER_PRECISION;
        uint256 addedNavUsd8 = (effectiveAmount * priceUsd8) / 1e8;
        if (addedNavUsd8 == 0) revert ZeroAmount();

        require(equity.transferFrom(msg.sender, address(this), rawAmount), "TRANSFER_FAILED");

        if (totalSupply == 0 || preNav == 0) {
            sharesMinted = addedNavUsd8 * USD8_TO_SHARE18;
        } else {
            sharesMinted = (addedNavUsd8 * totalSupply) / preNav;
        }
        if (sharesMinted == 0) revert ZeroAmount();

        totalSupply += sharesMinted;
        balanceOf[msg.sender] += sharesMinted;
        emit Transfer(address(0), msg.sender, sharesMinted);

        emit DepositNormalized(
            msg.sender,
            token,
            rawAmount,
            effectiveAmount,
            addedNavUsd8,
            sharesMinted,
            sharePriceUsd18()
        );
    }

    /// @notice Redeems vault shares for a pro-rata slice of every B20 asset in the basket.
    ///         Intentionally remains available even if the circuit breaker is active so participants are never locked.
    function withdrawBasket(uint256 shares) external nonReentrant returns (uint256[] memory amountsOut) {
        policyRegistry.requireEligible(msg.sender);
        if (shares == 0) revert ZeroAmount();
        uint256 userBal = balanceOf[msg.sender];
        if (userBal < shares) revert InsufficientShares();

        uint256 supplyBefore = totalSupply;
        uint256 navBefore = _tryTotalNavUsd8();
        uint256 redeemedNavUsd8 = (navBefore * shares) / supplyBefore;

        unchecked {
            balanceOf[msg.sender] = userBal - shares;
            totalSupply = supplyBefore - shares;
        }
        emit Transfer(msg.sender, address(0), shares);

        uint256 len = basket.length;
        amountsOut = new uint256[](len);
        for (uint256 i = 0; i < len; i++) {
            B20TestEquity eq = B20TestEquity(basket[i]);
            uint256 bal = eq.balanceOf(address(this));
            uint256 outAmt = (bal * shares) / supplyBefore;
            amountsOut[i] = outAmt;
            if (outAmt > 0) {
                require(eq.transfer(msg.sender, outAmt), "TRANSFER_FAILED");
            }
        }

        uint256 priceAfter = totalSupply == 0 ? 1e18 : (_tryTotalNavUsd8() * 1e28) / totalSupply;
        emit WithdrawProportional(msg.sender, shares, redeemedNavUsd8, priceAfter);
    }

    // -------------------------------------------------------------------------
    // Corporate Action Sync & Watchdog Circuit Breakers
    // -------------------------------------------------------------------------

    /// @notice Synchronizes a B20 token's corporate-action multiplier and trips the circuit breaker
    ///         if an anomalous multiplier jump exceeds `maxMultiplierJumpBps`.
    function syncCorporateAction(address token) external returns (bool tripped) {
        if (!isBasketAsset[token]) revert UnsupportedAsset(token);
        uint256 oldMult = lastSyncedMultiplier[token];
        uint256 newMult = B20TestEquity(token).multiplier();
        uint256 ratioBps = _multiplierRatioBps(oldMult, newMult);

        if (ratioBps > maxMultiplierJumpBps) {
            circuitBreakerTripped = true;
            emit CircuitBreakerTripped(REASON_MULTIPLIER_JUMP, token, ratioBps, maxMultiplierJumpBps);
            return true;
        }

        uint256 navNow = _tryTotalNavUsd8();
        lastSyncedMultiplier[token] = newMult;
        uint256 sp = totalSupply == 0 ? 1e18 : (navNow * 1e28) / totalSupply;
        emit CorporateActionSynced(token, oldMult, newMult, navNow, navNow, sp);
        return false;
    }

    /// @notice Permissionless watchdog that latches the circuit breaker if any basket NAV feed goes stale while market is open.
    function checkAndTripStaleCircuitBreaker(address token) external returns (bool tripped) {
        if (!isBasketAsset[token]) revert UnsupportedAsset(token);
        (bool stale, uint256 ageSeconds) = navOracle.isStale(token);
        if (stale) {
            circuitBreakerTripped = true;
            emit CircuitBreakerTripped(REASON_STALE_NAV, token, ageSeconds, navOracle.maxStaleAge());
            return true;
        }
        return false;
    }

    // -------------------------------------------------------------------------
    // EIP-712 Autonomous Agent Rebalance
    // -------------------------------------------------------------------------

    function domainSeparator() public view returns (bytes32) {
        return keccak256(
            abi.encode(
                EIP712_DOMAIN_TYPEHASH,
                keccak256(bytes(name)),
                keccak256(bytes("1")),
                block.chainid,
                address(this)
            )
        );
    }

    function hashResearchAttestation(ResearchAttestation calldata att) public view returns (bytes32) {
        bytes32 weightsHash = _hashWeights(att.targetWeightsBps);
        bytes32 structHash = keccak256(
            abi.encode(
                RESEARCH_ATTESTATION_TYPEHASH,
                att.nonce,
                att.deadline,
                att.thesisHash,
                weightsHash,
                att.expectedTotalNavUsd8
            )
        );
        return keccak256(abi.encodePacked("\x19\x01", domainSeparator(), structHash));
    }

    /// @notice Executes an autonomous EIP-712 signed research rebalance across the B20 basket.
    function executeAgentRebalance(ResearchAttestation calldata att, bytes calldata signature)
        external
        nonReentrant
        whenNotTripped
    {
        if (block.timestamp > att.deadline) revert ExpiredAttestation(att.deadline, block.timestamp);
        if (att.nonce != agentNonce) revert InvalidNonce(agentNonce, att.nonce);

        // Verify EIP-712 signature from authorized researchAgent
        bytes32 digest = hashResearchAttestation(att);
        address recovered = _recoverSigner(digest, signature);
        if (recovered != researchAgent) revert InvalidSignature();

        uint256 len = basket.length;
        if (att.targetWeightsBps.length != len) revert InvalidWeightsLength();

        // Validate target weight sum & single-asset concentration cap
        uint256 weightSum;
        for (uint256 i = 0; i < len; i++) {
            uint16 w = att.targetWeightsBps[i];
            if (w > maxConcentrationBps) revert ConcentrationLimitExceeded(i, w, maxConcentrationBps);
            weightSum += w;
        }
        if (weightSum != BPS_DENOMINATOR) revert WeightsMustSumTo10000(weightSum);

        // Read fresh NAVs & enforce multiplier jump guard across entire basket
        uint256[] memory prices = new uint256[](len);
        uint256[] memory mults = new uint256[](len);
        uint256[] memory preVals = new uint256[](len);
        uint256 preNav;

        for (uint256 i = 0; i < len; i++) {
            address tok = basket[i];
            _requireMultiplierWithinGuard(tok);
            (uint256 p,,) = navOracle.getValidatedPrice(tok);
            uint256 m = B20TestEquity(tok).multiplier();
            lastSyncedMultiplier[tok] = m;

            prices[i] = p;
            mults[i] = m;
            uint256 effBal = (B20TestEquity(tok).balanceOf(address(this)) * m) / MULTIPLIER_PRECISION;
            uint256 val = (effBal * p) / 1e8;
            preVals[i] = val;
            preNav += val;
        }
        if (preNav == 0) revert EmptyVault();

        // Check expected NAV slippage bound
        uint256 navDiff = preNav > att.expectedTotalNavUsd8
            ? preNav - att.expectedTotalNavUsd8
            : att.expectedTotalNavUsd8 - preNav;
        if ((navDiff * BPS_DENOMINATOR) > (preNav * maxNavSlippageBps)) {
            revert NavSlippageExceeded(preNav, att.expectedTotalNavUsd8);
        }

        // Compute one-way portfolio turnover in bps: sum(|target_i - current_i|) / 2
        uint256 absWeightDeltaSum;
        for (uint256 i = 0; i < len; i++) {
            uint256 currW = (preVals[i] * BPS_DENOMINATOR) / preNav;
            uint256 tgtW = att.targetWeightsBps[i];
            absWeightDeltaSum += tgtW > currW ? tgtW - currW : currW - tgtW;
        }
        uint256 turnoverBps = absWeightDeltaSum / 2;
        if (turnoverBps > maxTurnoverBps) revert TurnoverLimitExceeded(turnoverBps, maxTurnoverBps);

        // Consume nonce BEFORE external token transfers (CEI)
        agentNonce = att.nonce + 1;
        lastThesisHash = att.thesisHash;
        lastRebalanceAt = block.timestamp;

        // Execute atomic settlement against settlementPool
        _settleRebalance(preNav, att.targetWeightsBps, prices, mults);

        // Verify post-rebalance NAV conservation (within 1 bps + dust floor)
        uint256 postNav = totalNavUsd8();
        uint256 postDiff = postNav > preNav ? postNav - preNav : preNav - postNav;
        uint256 maxAllowedDust = (preNav / BPS_DENOMINATOR) + 2_000;
        if (postDiff > maxAllowedDust) revert NavConservationViolated(preNav, postNav);

        emit AgentRebalanceExecuted(
            att.nonce,
            researchAgent,
            att.thesisHash,
            att.targetWeightsBps,
            turnoverBps,
            preNav,
            postNav
        );
    }

    function _settleRebalance(
        uint256 preNav,
        uint16[] calldata targetWeightsBps,
        uint256[] memory prices,
        uint256[] memory mults
    ) internal {
        uint256 len = basket.length;
        uint256[] memory targetRaws = new uint256[](len);
        for (uint256 i = 0; i < len; i++) {
            uint256 targetVal = (preNav * targetWeightsBps[i]) / BPS_DENOMINATOR;
            uint256 denom = mults[i] * prices[i];
            targetRaws[i] = (targetVal * 1e26 + (denom / 2)) / denom;
        }

        for (uint256 i = 0; i < len; i++) {
            B20TestEquity eq = B20TestEquity(basket[i]);
            uint256 currRaw = eq.balanceOf(address(this));
            if (currRaw > targetRaws[i]) {
                require(eq.transfer(settlementPool, currRaw - targetRaws[i]), "SELL_LEG_FAILED");
            }
        }
        for (uint256 i = 0; i < len; i++) {
            B20TestEquity eq = B20TestEquity(basket[i]);
            uint256 currRaw = eq.balanceOf(address(this));
            if (targetRaws[i] > currRaw) {
                require(eq.transferFrom(settlementPool, address(this), targetRaws[i] - currRaw), "BUY_LEG_FAILED");
            }
        }
    }

    // -------------------------------------------------------------------------
    // ERC-20 Vault Share Transfers (PolicyRegistry Protected)
    // -------------------------------------------------------------------------

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        emit Approval(msg.sender, spender, amount);
        return true;
    }

    function transfer(address to, uint256 amount) external returns (bool) {
        _transferShares(msg.sender, to, amount);
        return true;
    }

    function transferFrom(address from, address to, uint256 amount) external returns (bool) {
        uint256 allowed = allowance[from][msg.sender];
        if (allowed != type(uint256).max) {
            if (allowed < amount) revert InsufficientAllowance();
            unchecked {
                allowance[from][msg.sender] = allowed - amount;
            }
        }
        _transferShares(from, to, amount);
        return true;
    }

    function _transferShares(address from, address to, uint256 amount) internal {
        if (to == address(0)) revert ZeroAddress();
        policyRegistry.requireEligible(from);
        policyRegistry.requireEligible(to);
        uint256 bal = balanceOf[from];
        if (bal < amount) revert InsufficientShares();
        unchecked {
            balanceOf[from] = bal - amount;
            balanceOf[to] += amount;
        }
        emit Transfer(from, to, amount);
    }

    // -------------------------------------------------------------------------
    // Internal Helpers
    // -------------------------------------------------------------------------

    function _hashWeights(uint16[] calldata weights) internal pure returns (bytes32) {
        bytes32[] memory padded = new bytes32[](weights.length);
        for (uint256 i = 0; i < weights.length; i++) {
            padded[i] = bytes32(uint256(weights[i]));
        }
        return keccak256(abi.encodePacked(padded));
    }

    function _recoverSigner(bytes32 digest, bytes calldata signature) internal pure returns (address) {
        if (signature.length != 65) revert InvalidSignature();
        bytes32 r;
        bytes32 s;
        uint8 v;
        assembly {
            r := calldataload(signature.offset)
            s := calldataload(add(signature.offset, 32))
            v := byte(0, calldataload(add(signature.offset, 64)))
        }
        if (v < 27) v += 27;
        if (v != 27 && v != 28) revert InvalidSignature();
        if (uint256(s) > SECP256K1_HALF_N) revert InvalidSignature();
        address signer = ecrecover(digest, v, r, s);
        if (signer == address(0)) revert InvalidSignature();
        return signer;
    }

    function _multiplierRatioBps(uint256 oldMult, uint256 newMult) internal pure returns (uint256) {
        if (oldMult == 0 || newMult == 0) return type(uint256).max;
        if (newMult >= oldMult) return (newMult * BPS_DENOMINATOR) / oldMult;
        return (oldMult * BPS_DENOMINATOR) / newMult;
    }

    function _requireMultiplierWithinGuard(address token) internal view {
        uint256 oldMult = lastSyncedMultiplier[token];
        uint256 newMult = B20TestEquity(token).multiplier();
        uint256 ratioBps = _multiplierRatioBps(oldMult, newMult);
        if (ratioBps > maxMultiplierJumpBps) {
            revert MultiplierJumpExceedsGuard(token, ratioBps, maxMultiplierJumpBps);
        }
    }

    function _tryTotalNavUsd8() internal view returns (uint256 total) {
        uint256 len = basket.length;
        for (uint256 i = 0; i < len; i++) {
            address tok = basket[i];
            (, int256 ans,,,) = navOracle.latestRoundData(tok);
            if (ans > 0) {
                uint256 effBal = B20TestEquity(tok).effectiveBalanceOf(address(this));
                total += (effBal * uint256(ans)) / 1e8;
            }
        }
    }
}
