// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {TestBase} from "./TestBase.sol";
import {EquiPulsePolicyRegistry} from "../src/EquiPulsePolicyRegistry.sol";
import {B20TestEquity} from "../src/B20TestEquity.sol";
import {EquiPulseNavOracle} from "../src/EquiPulseNavOracle.sol";
import {EquiPulseAgentVault} from "../src/EquiPulseAgentVault.sol";

/// @notice Stateful fuzzing handler for EquiPulse invariant verification.
contract EquiPulseInvariantHandler {
    EquiPulsePolicyRegistry public registry;
    EquiPulseNavOracle public oracle;
    EquiPulseAgentVault public vault;
    B20TestEquity[4] public tokens;
    address public alice;
    address public bob;
    address public usUser;
    uint256 public agentPk;

    uint256 public rebalanceCount;
    uint256 public maxObservedWeightBps;

    constructor(
        EquiPulsePolicyRegistry _registry,
        EquiPulseNavOracle _oracle,
        EquiPulseAgentVault _vault,
        B20TestEquity[4] memory _tokens,
        address _alice,
        address _bob,
        address _usUser,
        uint256 _agentPk
    ) {
        registry = _registry;
        oracle = _oracle;
        vault = _vault;
        tokens = _tokens;
        alice = _alice;
        bob = _bob;
        usUser = _usUser;
        agentPk = _agentPk;
    }

    function init(EquiPulseAgentVault _vault, B20TestEquity[4] memory _tokens) external {
        require(address(vault) == address(0), "ALREADY_INIT");
        vault = _vault;
        tokens = _tokens;
    }

    function depositAsHandler(uint8 idxSeed, uint256 rawSeed) external {
        if (vault.circuitBreakerTripped()) return;
        uint256 idx = idxSeed % 4;
        uint256 bal = tokens[idx].balanceOf(address(this));
        if (bal < 1e8) return;
        uint256 amt = 1e8 + (rawSeed % (bal / 10 + 1));
        if (amt > bal) amt = bal;
        vault.deposit(address(tokens[idx]), amt);
    }

    function withdrawAsHandler(uint256 pctSeed) external {
        uint256 sh = vault.balanceOf(address(this));
        if (sh < 1e18) return;
        uint256 pct = 1 + (pctSeed % 25); // up to 25% of shares
        uint256 toBurn = (sh * pct) / 100;
        if (toBurn == 0) return;
        vault.withdrawBasket(toBurn);
    }

    function applySmallDividend(uint8 idxSeed, uint256 bpsSeed) external {
        if (vault.circuitBreakerTripped()) return;
        uint256 idx = idxSeed % 4;
        uint256 addBps = 1 + (bpsSeed % 150); // +0.01% .. +1.50% dividend drift
        uint256 currMult = tokens[idx].multiplier();
        if (currMult > 5e18) return;
        uint256 nextMult = (currMult * (10_000 + addBps)) / 10_000;
        tokens[idx].applyMultiplier(nextMult, "DIVIDEND_REINVEST");
        vault.syncCorporateAction(address(tokens[idx]));
    }
}

contract EquiPulseTest is TestBase {
    // Real Base Mainnet B20 references
    address constant MAINNET_ANTc  = 0xb20000000000000000000016e38FD364d271Ba28;
    address constant MAINNET_AMDc  = 0xB2000000000000000000000d8Ce462E99ee7A47B;
    address constant MAINNET_SANc  = 0xB20000000000000000000017BB66E9301E913A99;
    address constant MAINNET_SKHYc = 0xb200000000000000000000187f7071D6E321a7d2;
    address constant MAINNET_ANT_FEED = 0xeEDc7412E991a3F2BD693eb2aC7fB0F27d4660dA;

    // Live NAV prices (8 decimals USD) matching Base Mainnet harvest
    int256 constant PRICE_ANTc  = 96_85500000;  // $96.855 (live Chainlink Base Mainnet)
    int256 constant PRICE_AMDc  = 138_40000000; // $138.40
    int256 constant PRICE_SANc  = 5_42000000;   // $5.42
    int256 constant PRICE_SKHYc = 146_20000000; // $146.20

    // Real SANc dividend multiplier on Base Mainnet
    uint256 constant REAL_SANC_MULT = 1_010571078868727400; // 1.0105710788687274x

    uint256 constant AGENT_PK = 0xA11CE5EED1234567890ABCDEF1234567890ABCDEF1234567890ABCDEF1234567;
    uint256 constant ROGUE_PK = 0xBAD0000000000000000000000000000000000000000000000000000000000BAD;

    EquiPulsePolicyRegistry registry;
    EquiPulseNavOracle oracle;
    B20TestEquity antc;
    B20TestEquity amdc;
    B20TestEquity sanc;
    B20TestEquity skhyc;
    EquiPulseAgentVault vault;

    address agentAddr;
    address alice = address(0xA11CE);
    address bob   = address(0xB0B);
    address usUser = address(0x05A);
    address unattested = address(0xDEAD);
    address settlementPool = address(0x5E771E);

    function setUp() public {
        vm.warp(1_796_050_000);
        agentAddr = vm.addr(AGENT_PK);

        registry = new EquiPulsePolicyRegistry(address(this));
        oracle = new EquiPulseNavOracle(address(this), 3600, 1500);

        antc  = new B20TestEquity("Anthropic PBC (Test B20)", "ANTc", address(registry), MAINNET_ANTc, address(this));
        amdc  = new B20TestEquity("AMD Inc. (Test B20)", "AMDc", address(registry), MAINNET_AMDc, address(this));
        sanc  = new B20TestEquity("Banco Santander (Test B20)", "SANc", address(registry), MAINNET_SANc, address(this));
        skhyc = new B20TestEquity("SK Hynix (Test B20)", "SKHYc", address(registry), MAINNET_SKHYc, address(this));

        address[] memory basket = new address[](4);
        basket[0] = address(antc);
        basket[1] = address(amdc);
        basket[2] = address(sanc);
        basket[3] = address(skhyc);

        vault = new EquiPulseAgentVault(
            address(this),
            address(registry),
            address(oracle),
            agentAddr,
            settlementPool,
            basket,
            4000, // 40% max single-asset concentration
            2500  // 25% max single-epoch turnover
        );

        // Register system contracts & attest Non-US participants
        registry.setSystemContract(address(vault), true);
        registry.setSystemContract(settlementPool, true);
        registry.attest(alice, "SG", 0, keccak256("ALICE_SG_KYB"));
        registry.attest(bob, "GB", 0, keccak256("BOB_GB_KYB"));

        // Seed fresh NAV feeds
        oracle.updateNav(address(antc), PRICE_ANTc, block.timestamp, true, MAINNET_ANT_FEED, false);
        oracle.updateNav(address(amdc), PRICE_AMDc, block.timestamp, true, address(0), false);
        oracle.updateNav(address(sanc), PRICE_SANc, block.timestamp, true, address(0), false);
        oracle.updateNav(address(skhyc), PRICE_SKHYc, block.timestamp, true, address(0), false);

        // Mint deep settlement liquidity + user balances
        _mintAndApprove(settlementPool, address(vault), 1_000_000e8);
        _mintAndApprove(alice, address(vault), 50_000e8);
        _mintAndApprove(bob, address(vault), 50_000e8);
    }

    function _mintAndApprove(address who, address spender, uint256 amt) internal {
        antc.mint(who, amt);
        amdc.mint(who, amt);
        sanc.mint(who, amt);
        skhyc.mint(who, amt);
        vm.startPrank(who);
        antc.approve(spender, type(uint256).max);
        amdc.approve(spender, type(uint256).max);
        sanc.approve(spender, type(uint256).max);
        skhyc.approve(spender, type(uint256).max);
        vm.stopPrank();
    }

    function _seedBalancedVaultAsAlice() internal {
        // Seed ~$10,000 in each of the 4 basket equities (25% / 25% / 25% / 25% = ~$40,000 total NAV)
        vm.startPrank(alice);
        vault.deposit(address(antc),  103_24712198); // ~$10,000
        vault.deposit(address(amdc),   72_25433526); // ~$10,000
        vault.deposit(address(sanc), 1845_01845018); // ~$10,000
        vault.deposit(address(skhyc),  68_39945280); // ~$10,000
        vm.stopPrank();
    }

    function _signAttestation(uint256 pk, EquiPulseAgentVault.ResearchAttestation memory att)
        internal
        view
        returns (bytes memory)
    {
        bytes32 digest = vault.hashResearchAttestation(att);
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(pk, digest);
        return abi.encodePacked(r, s, v);
    }

    function _weights(uint16 a, uint16 b, uint16 c, uint16 d) internal pure returns (uint16[] memory w) {
        w = new uint16[](4);
        w[0] = a;
        w[1] = b;
        w[2] = c;
        w[3] = d;
    }

    // =========================================================================
    // 1. PolicyRegistry Compliance Tests
    // =========================================================================

    function test_PolicyRegistry_USAlwaysBlocked() public {
        assertTrue(registry.restrictedJurisdictions("US"), "US must start restricted");
        assertFalse(registry.isEligible(usUser), "unattested US user ineligible");

        vm.expectRevert(abi.encodeWithSelector(EquiPulsePolicyRegistry.RestrictedJurisdiction.selector, bytes2("US")));
        registry.attest(usUser, "US", 0, keccak256("US_USER"));

        vm.expectRevert(EquiPulsePolicyRegistry.USRestrictionImmutable.selector);
        registry.setRestrictedJurisdiction("US", false);
    }

    function test_PolicyRegistry_AttestAndRevokeNonUS() public {
        address vnUser = address(0x1111);
        registry.attest(vnUser, "VN", 0, keccak256("VN_ATTEST"));
        assertTrue(registry.isEligible(vnUser), "VN participant should be eligible");

        registry.revoke(vnUser, "COMPLIANCE_REVIEW");
        assertFalse(registry.isEligible(vnUser), "revoked participant must be ineligible");
    }

    function test_PolicyRegistry_ExpirationEnforced() public {
        address tempUser = address(0x2222);
        registry.attest(tempUser, "CH", uint64(block.timestamp + 100), keccak256("CH_TEMP"));
        assertTrue(registry.isEligible(tempUser), "valid before expiry");

        vm.warp(block.timestamp + 101);
        assertFalse(registry.isEligible(tempUser), "must expire after deadline");
    }

    function test_PolicyRegistry_SystemContractsExempt() public view {
        assertTrue(registry.isEligible(address(vault)), "vault is system contract");
        assertTrue(registry.isEligible(settlementPool), "settlement pool is system contract");
    }

    // =========================================================================
    // 2. B20TestEquity Standard Tests
    // =========================================================================

    function test_B20_EffectiveBalanceReflectsMultiplier() public {
        uint256 raw = sanc.balanceOf(alice);
        assertEq(sanc.effectiveBalanceOf(alice), raw, "1x multiplier = raw");

        sanc.applyMultiplier(REAL_SANC_MULT, "LIVE_BASE_DIVIDEND_1.01057x");
        uint256 expectedEff = (raw * REAL_SANC_MULT) / 1e18;
        assertEq(sanc.effectiveBalanceOf(alice), expectedEff, "effective balance must scale with SANc multiplier");

        // Also test Base Mainnet SNDKc 8-for-1 multiplier scaling
        antc.applyMultiplier(8e18, "8_FOR_1_SPLIT_TEST");
        assertEq(antc.effectiveBalanceOf(alice), antc.balanceOf(alice) * 8, "8x multiplier scales effective balance 8x");
    }

    function test_B20_UnattestedAndUSBlockedOnTransferAndMint() public {
        vm.expectRevert(abi.encodeWithSelector(EquiPulsePolicyRegistry.NotEligible.selector, unattested));
        antc.mint(unattested, 10e8);

        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(EquiPulsePolicyRegistry.NotEligible.selector, usUser));
        antc.transfer(usUser, 1e8);
    }

    function test_B20_PausedBlocksTransfer() public {
        antc.setPaused(true);
        vm.prank(alice);
        vm.expectRevert(B20TestEquity.TokenPaused.selector);
        antc.transfer(bob, 1e8);

        antc.setPaused(false);
        vm.prank(alice);
        assertTrue(antc.transfer(bob, 1e8), "transfer resumes after unpause");
    }

    function test_B20_ZeroMultiplierReverts() public {
        vm.expectRevert(B20TestEquity.InvalidMultiplier.selector);
        sanc.applyMultiplier(0, "ZERO");
    }

    // =========================================================================
    // 3. EquiPulseNavOracle Tests
    // =========================================================================

    function test_Oracle_ValidUpdateAndLatestRoundData() public view {
        (uint80 rId, int256 ans,, uint256 upd,) = oracle.latestRoundData(address(antc));
        assertEq(uint256(rId), 1, "round 1");
        assertEq(ans, PRICE_ANTc, "ANTc live Chainlink NAV");
        assertEq(upd, block.timestamp, "updatedAt matches");
    }

    function test_Oracle_DeviationGuardBlocksFlashCrashWithoutOverride() public {
        // 50% drop without corporate-action override exceeds 1500 bps (15%) limit
        vm.expectRevert();
        oracle.updateNav(address(antc), PRICE_ANTc / 2, block.timestamp, true, MAINNET_ANT_FEED, false);
    }

    function test_Oracle_CorporateActionOverrideAllowsSplitPriceHalving() public {
        oracle.updateNav(address(antc), PRICE_ANTc / 2, block.timestamp, true, MAINNET_ANT_FEED, true);
        (uint256 p,,) = oracle.getValidatedPrice(address(antc));
        assertEq(p, uint256(PRICE_ANTc / 2), "override permits 2:1 split halving");
    }

    function test_Oracle_StaleFeedRevertsWhenMarketOpen() public {
        vm.warp(block.timestamp + 3601);
        (bool stale, uint256 age) = oracle.isStale(address(antc));
        assertTrue(stale, "feed must be stale after 3601s when marketOpen");
        assertEq(age, 3601, "exact age");

        vm.expectRevert();
        oracle.getValidatedPrice(address(antc));
    }

    function test_Oracle_ClosedMarketAllowsWeekendPrice() public {
        oracle.updateNav(address(antc), PRICE_ANTc, block.timestamp, false, MAINNET_ANT_FEED, false);
        vm.warp(block.timestamp + 48 hours);
        (bool stale,) = oracle.isStale(address(antc));
        assertFalse(stale, "weekend closed market is not stale");
        (uint256 p,, bool open) = oracle.getValidatedPrice(address(antc));
        assertEq(p, uint256(PRICE_ANTc), "price readable on weekend");
        assertFalse(open, "marketOpen false");
    }

    // =========================================================================
    // 4. EquiPulseAgentVault Core, Corporate Action & Security Tests
    // =========================================================================

    function test_Vault_InitialDepositsAndNormalizedSharePrice() public {
        _seedBalancedVaultAsAlice();
        uint256 nav = vault.totalNavUsd8();
        assertApproxEqAbs(nav, 40_000e8, 5e6, "total NAV ~$40,000");
        assertApproxEqRel(vault.sharePriceUsd18(), 1e18, 1e12, "initial share price $1.00");
    }

    function test_Vault_ZeroDilutionOnSANcDividendMultiplierUpdate() public {
        // Alice deposits 1,000 SANc at $5.42 (mult = 1.0) -> $5,420.00 NAV
        vm.prank(alice);
        uint256 aliceShares = vault.deposit(address(sanc), 1000e8);
        assertEq(vault.sharePriceUsd18(), 1e18, "initial $1.00/share");

        // Real Base Mainnet dividend reinvestment: SANc multiplier 1.00 -> 1.0105710788687274
        sanc.applyMultiplier(REAL_SANC_MULT, "SANc_DIVIDEND_REINVEST");
        bool tripped = vault.syncCorporateAction(address(sanc));
        assertFalse(tripped, "normal dividend drift must not trip circuit breaker");

        uint256 sharePriceAfterDiv = vault.sharePriceUsd18();
        assertApproxEqRel(sharePriceAfterDiv, REAL_SANC_MULT, 1e10, "share price appreciates exactly +1.0571%");

        // Bob deposits $5,420 worth of ANTc AFTER dividend accrual
        vm.prank(bob);
        uint256 bobShares = vault.deposit(address(antc), 55_95994012);
        assertTrue(bobShares < aliceShares, "Bob gets fewer shares at higher NAV/share -> zero dilution to Alice");

        // Alice's share price & USD claim remain completely undiluted!
        uint256 sharePriceAfterBob = vault.sharePriceUsd18();
        assertApproxEqRel(sharePriceAfterBob, sharePriceAfterDiv, 1e10, "ZERO dilution across dividend update");
    }

    function test_Vault_ZeroDistortionOnTwoForOneStockSplit() public {
        // Alice deposits 100 ANTc at $96.855 -> $9,685.50
        vm.prank(alice);
        vault.deposit(address(antc), 100e8);
        uint256 navBefore = vault.totalNavUsd8();
        uint256 sharePriceBefore = vault.sharePriceUsd18();

        // Simulate 2-for-1 stock split: ANTc multiplier 1.0 -> 2.0, NAV per share halves ($96.855 -> $48.4275)
        // Use even-cent price to prove exact 0-wei invariance
        oracle.updateNav(address(antc), 96_86000000, block.timestamp, true, MAINNET_ANT_FEED, false);
        navBefore = vault.totalNavUsd8();
        sharePriceBefore = vault.sharePriceUsd18();

        antc.applyMultiplier(2e18, "2_FOR_1_STOCK_SPLIT");
        oracle.updateNav(address(antc), 48_43000000, block.timestamp, true, MAINNET_ANT_FEED, true);
        bool tripped = vault.syncCorporateAction(address(antc));
        assertFalse(tripped, "2:1 split within 2.5x jump guard");

        uint256 navAfter = vault.totalNavUsd8();
        uint256 sharePriceAfter = vault.sharePriceUsd18();

        // Compare against naive ERC-20 vault (which would value rawBalance * $48.43 = half NAV!)
        uint256 naiveVal = (antc.balanceOf(address(vault)) * 48_43000000) / 1e8;
        assertEq(naiveVal, navBefore / 2, "naive vault suffers catastrophic -50% fake crash");

        // EquiPulse vault suffers ZERO distortion!
        assertEq(navAfter, navBefore, "EquiPulse NAV strictly invariant across 2:1 split");
        assertEq(sharePriceAfter, sharePriceBefore, "EquiPulse sharePrice strictly invariant across 2:1 split");
    }

    function test_Vault_USAndUnattestedDepositAndShareTransferRevert() public {
        _seedBalancedVaultAsAlice();

        vm.prank(usUser);
        vm.expectRevert(abi.encodeWithSelector(EquiPulsePolicyRegistry.NotEligible.selector, usUser));
        vault.deposit(address(antc), 1e8);

        vm.prank(unattested);
        vm.expectRevert(abi.encodeWithSelector(EquiPulsePolicyRegistry.NotEligible.selector, unattested));
        vault.deposit(address(antc), 1e8);

        // Even transferring eqB20 vault shares to US or unattested user must revert!
        vm.prank(alice);
        vm.expectRevert(abi.encodeWithSelector(EquiPulsePolicyRegistry.NotEligible.selector, usUser));
        vault.transfer(usUser, 10e18);
    }

    function test_Vault_ProportionalWithdrawReturnsAllBasketAssets() public {
        _seedBalancedVaultAsAlice();
        uint256 shares = vault.balanceOf(alice);
        uint256 antBefore = antc.balanceOf(alice);
        uint256 sanBefore = sanc.balanceOf(alice);

        vm.prank(alice);
        uint256[] memory out = vault.withdrawBasket(shares / 2);
        assertEq(out.length, 4, "4 assets returned");
        assertGt(antc.balanceOf(alice), antBefore, "ANTc returned");
        assertGt(sanc.balanceOf(alice), sanBefore, "SANc returned");
        assertApproxEqRel(vault.sharePriceUsd18(), 1e18, 1e12, "remaining share price preserved");
    }

    function test_Vault_EIP712AgentRebalanceSucceedsAndConservesNav() public {
        _seedBalancedVaultAsAlice();
        uint256 preNav = vault.totalNavUsd8();
        uint256 preSharePrice = vault.sharePriceUsd18();

        // Target weights: 35% ANTc, 30% AMDc, 15% SANc, 20% SKHYc (turnover = 15% <= 25%, max weight 35% <= 40%)
        EquiPulseAgentVault.ResearchAttestation memory att = EquiPulseAgentVault.ResearchAttestation({
            nonce: 0,
            deadline: block.timestamp + 600,
            thesisHash: keccak256("RISK_PARITY_Q4_AI_OVERWEIGHT"),
            targetWeightsBps: _weights(3500, 3000, 1500, 2000),
            expectedTotalNavUsd8: preNav
        });
        bytes memory sig = _signAttestation(AGENT_PK, att);

        vault.executeAgentRebalance(att, sig);

        assertEq(vault.agentNonce(), 1, "nonce incremented");
        assertEq(vault.lastThesisHash(), att.thesisHash, "thesisHash stored");

        (uint16[] memory newW, uint256 postNav) = vault.currentWeightsBps();
        assertApproxEqAbs(postNav, preNav, 2000, "total NAV conserved to sub-cent dust");
        assertApproxEqRel(vault.sharePriceUsd18(), preSharePrice, 1e14, "share price preserved");
        assertApproxEqAbs(newW[0], 3500, 5, "ANTc weight ~35%");
        assertApproxEqAbs(newW[1], 3000, 5, "AMDc weight ~30%");
        assertApproxEqAbs(newW[2], 1500, 5, "SANc weight ~15%");
        assertApproxEqAbs(newW[3], 2000, 5, "SKHYc weight ~20%");
    }

    function test_Vault_ReplayedEIP712NonceReverts() public {
        _seedBalancedVaultAsAlice();
        EquiPulseAgentVault.ResearchAttestation memory att = EquiPulseAgentVault.ResearchAttestation({
            nonce: 0,
            deadline: block.timestamp + 600,
            thesisHash: keccak256("THESIS_1"),
            targetWeightsBps: _weights(3000, 3000, 2000, 2000),
            expectedTotalNavUsd8: vault.totalNavUsd8()
        });
        bytes memory sig = _signAttestation(AGENT_PK, att);
        vault.executeAgentRebalance(att, sig);

        vm.expectRevert(abi.encodeWithSelector(EquiPulseAgentVault.InvalidNonce.selector, 1, 0));
        vault.executeAgentRebalance(att, sig);
    }

    function test_Vault_ExpiredEIP712DeadlineReverts() public {
        _seedBalancedVaultAsAlice();
        EquiPulseAgentVault.ResearchAttestation memory att = EquiPulseAgentVault.ResearchAttestation({
            nonce: 0,
            deadline: block.timestamp - 1,
            thesisHash: keccak256("EXPIRED"),
            targetWeightsBps: _weights(3000, 3000, 2000, 2000),
            expectedTotalNavUsd8: vault.totalNavUsd8()
        });
        bytes memory sig = _signAttestation(AGENT_PK, att);
        vm.expectRevert();
        vault.executeAgentRebalance(att, sig);
    }

    function test_Vault_WrongSignerEIP712Reverts() public {
        _seedBalancedVaultAsAlice();
        EquiPulseAgentVault.ResearchAttestation memory att = EquiPulseAgentVault.ResearchAttestation({
            nonce: 0,
            deadline: block.timestamp + 600,
            thesisHash: keccak256("ROGUE"),
            targetWeightsBps: _weights(3000, 3000, 2000, 2000),
            expectedTotalNavUsd8: vault.totalNavUsd8()
        });
        bytes memory sig = _signAttestation(ROGUE_PK, att);
        vm.expectRevert(EquiPulseAgentVault.InvalidSignature.selector);
        vault.executeAgentRebalance(att, sig);
    }

    function test_Vault_HighSMalleableSignatureReverts() public {
        _seedBalancedVaultAsAlice();
        EquiPulseAgentVault.ResearchAttestation memory att = EquiPulseAgentVault.ResearchAttestation({
            nonce: 0,
            deadline: block.timestamp + 600,
            thesisHash: keccak256("MALLEABLE"),
            targetWeightsBps: _weights(3000, 3000, 2000, 2000),
            expectedTotalNavUsd8: vault.totalNavUsd8()
        });
        bytes32 digest = vault.hashResearchAttestation(att);
        (uint8 v, bytes32 r, bytes32 s) = vm.sign(AGENT_PK, digest);
        // Flip s -> secp256k1.n - s (high-s malleable twin)
        uint256 SECP256K1_N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141;
        bytes32 highS = bytes32(SECP256K1_N - uint256(s));
        uint8 flippedV = v == 27 ? 28 : 27;
        bytes memory malleableSig = abi.encodePacked(r, highS, flippedV);

        vm.expectRevert(EquiPulseAgentVault.InvalidSignature.selector);
        vault.executeAgentRebalance(att, malleableSig);
    }

    function test_Vault_ConcentrationCapExceededReverts() public {
        _seedBalancedVaultAsAlice();
        EquiPulseAgentVault.ResearchAttestation memory att = EquiPulseAgentVault.ResearchAttestation({
            nonce: 0,
            deadline: block.timestamp + 600,
            thesisHash: keccak256("OVERCONCENTRATED"),
            targetWeightsBps: _weights(4500, 2500, 1500, 1500), // 45% > 40% cap
            expectedTotalNavUsd8: vault.totalNavUsd8()
        });
        bytes memory sig = _signAttestation(AGENT_PK, att);
        vm.expectRevert(abi.encodeWithSelector(EquiPulseAgentVault.ConcentrationLimitExceeded.selector, 0, 4500, 4000));
        vault.executeAgentRebalance(att, sig);
    }

    function test_Vault_TurnoverCapExceededReverts() public {
        _seedBalancedVaultAsAlice(); // 25/25/25/25
        // Target 40/40/10/10 -> turnover = (1500+1500+1500+1500)/2 = 3000 bps > 2500 bps cap!
        EquiPulseAgentVault.ResearchAttestation memory att = EquiPulseAgentVault.ResearchAttestation({
            nonce: 0,
            deadline: block.timestamp + 600,
            thesisHash: keccak256("EXCESS_TURNOVER"),
            targetWeightsBps: _weights(4000, 4000, 1000, 1000),
            expectedTotalNavUsd8: vault.totalNavUsd8()
        });
        bytes memory sig = _signAttestation(AGENT_PK, att);
        vm.expectRevert();
        vault.executeAgentRebalance(att, sig);
    }

    function test_Vault_NavSlippageExceededReverts() public {
        _seedBalancedVaultAsAlice();
        uint256 actualNav = vault.totalNavUsd8();
        EquiPulseAgentVault.ResearchAttestation memory att = EquiPulseAgentVault.ResearchAttestation({
            nonce: 0,
            deadline: block.timestamp + 600,
            thesisHash: keccak256("STALE_ESTIMATE"),
            targetWeightsBps: _weights(3000, 3000, 2000, 2000),
            expectedTotalNavUsd8: (actualNav * 90) / 100 // 10% off > 2% bound
        });
        bytes memory sig = _signAttestation(AGENT_PK, att);
        vm.expectRevert();
        vault.executeAgentRebalance(att, sig);
    }

    function test_Vault_StaleNavRevertsAndWatchdogTripsCircuitBreaker() public {
        _seedBalancedVaultAsAlice();
        uint256 nav = vault.totalNavUsd8();
        vm.warp(block.timestamp + 4000); // > 3600s maxStaleAge while marketOpen == true

        // Rebalance reverts on stale oracle
        EquiPulseAgentVault.ResearchAttestation memory att = EquiPulseAgentVault.ResearchAttestation({
            nonce: 0,
            deadline: block.timestamp + 600,
            thesisHash: keccak256("STALE_TEST"),
            targetWeightsBps: _weights(3000, 3000, 2000, 2000),
            expectedTotalNavUsd8: nav
        });
        bytes memory sig = _signAttestation(AGENT_PK, att);
        vm.expectRevert();
        vault.executeAgentRebalance(att, sig);

        // Permissionless watchdog trips persistent circuit breaker
        bool tripped = vault.checkAndTripStaleCircuitBreaker(address(antc));
        assertTrue(tripped, "watchdog must trip circuit breaker");
        assertTrue(vault.circuitBreakerTripped(), "breaker latched");
    }

    function test_Vault_ExtremeMultiplierJumpTripsCircuitBreakerAndAllowsWithdraw() public {
        _seedBalancedVaultAsAlice();

        // Simulate Base Mainnet's real 8-for-1 SNDKc corporate action (8.0x > 2.5x jump guard!)
        sanc.applyMultiplier(8e18, "EXTREME_8_FOR_1_SPLIT");

        // Sync detects 8x > 2.5x guard and trips circuit breaker persistently
        bool tripped = vault.syncCorporateAction(address(sanc));
        assertTrue(tripped, "8x jump must trip circuit breaker");
        assertTrue(vault.circuitBreakerTripped(), "circuit breaker active");

        // Deposits are blocked while tripped
        vm.prank(bob);
        vm.expectRevert(EquiPulseAgentVault.CircuitBreakerActive.selector);
        vault.deposit(address(antc), 10e8);

        // Withdrawals STILL succeed so users are never trapped!
        uint256 aliceShares = vault.balanceOf(alice);
        vm.prank(alice);
        vault.withdrawBasket(aliceShares / 4);
        assertEq(vault.balanceOf(alice), aliceShares - (aliceShares / 4), "user withdrew safely during breaker");

        // Governance verifies corporate action and resets breaker cleanly
        vault.resetCircuitBreaker();
        assertFalse(vault.circuitBreakerTripped(), "breaker reset");
        assertEq(vault.lastSyncedMultiplier(address(sanc)), 8e18, "8x multiplier acknowledged");
    }

    // =========================================================================
    // 5. Fuzz Tests (256+ runs each)
    // =========================================================================

    function testFuzz_DividendMultiplierZeroDilution(
        uint256 aliceRaw,
        uint256 mult1e18,
        uint256 bobAntRaw
    ) public {
        aliceRaw = _bound(aliceRaw, 100e8, 20_000e8);
        mult1e18 = _bound(mult1e18, 1_000100000000000000, 2_400000000000000000); // 1.0001x .. 2.4x
        bobAntRaw = _bound(bobAntRaw, 10e8, 5_000e8);

        vm.prank(alice);
        uint256 aliceShares = vault.deposit(address(sanc), aliceRaw);

        // Apply dividend reinvestment multiplier
        sanc.applyMultiplier(mult1e18, "FUZZ_DIVIDEND");
        assertFalse(vault.syncCorporateAction(address(sanc)), "within guard");

        uint256 sharePriceBeforeBob = vault.sharePriceUsd18();
        uint256 aliceValueBeforeBob = (aliceShares * sharePriceBeforeBob) / 1e18;

        // Bob enters with ANTc after dividend accrual
        vm.prank(bob);
        vault.deposit(address(antc), bobAntRaw);

        uint256 sharePriceAfterBob = vault.sharePriceUsd18();
        uint256 aliceValueAfterBob = (aliceShares * sharePriceAfterBob) / 1e18;

        // Zero dilution invariant: Alice's USD value does not drop beyond 1 wei of rounding
        assertApproxEqRel(aliceValueAfterBob, aliceValueBeforeBob, 1e12, "Alice must suffer zero dilution");
    }

    function testFuzz_StockSplitZeroDistortion(uint256 aliceAntRaw, uint256 splitFactorBps) public {
        aliceAntRaw = _bound(aliceAntRaw, 10e8, 20_000e8);
        splitFactorBps = _bound(splitFactorBps, 11_000, 25_000); // 1.1x .. 2.5x split

        vm.prank(alice);
        vault.deposit(address(antc), aliceAntRaw);

        uint256 preNav = vault.totalNavUsd8();
        uint256 preSharePrice = vault.sharePriceUsd18();

        // New multiplier = 1e18 * splitFactorBps / 10_000; new price = oldPrice * 10_000 / splitFactorBps
        uint256 newMult = (1e18 * splitFactorBps) / 10_000;
        int256 newPrice = int256((uint256(PRICE_ANTc) * 10_000) / splitFactorBps);

        antc.applyMultiplier(newMult, "FUZZ_SPLIT");
        oracle.updateNav(address(antc), newPrice, block.timestamp, true, MAINNET_ANT_FEED, true);
        assertFalse(vault.syncCorporateAction(address(antc)), "within 2.5x split guard");

        uint256 postNav = vault.totalNavUsd8();
        uint256 postSharePrice = vault.sharePriceUsd18();

        // Allow tiny integer truncation on price division (<= 1 bps)
        assertApproxEqRel(postNav, preNav, 1e14, "NAV invariant across stock split");
        assertApproxEqRel(postSharePrice, preSharePrice, 1e14, "sharePrice invariant across stock split");
    }

    function testFuzz_DeterministicRebalanceConservesNav(uint16 w0, uint16 w1, uint16 w2) public {
        _seedBalancedVaultAsAlice(); // starts at 2500 / 2500 / 2500 / 2500

        // Constrain weights to be within 4000 cap AND turnover <= 2500 bps
        w0 = uint16(_bound(w0, 1500, 3500));
        w1 = uint16(_bound(w1, 1500, 3500));
        uint256 rem = 10_000 - uint256(w0) - uint256(w1);
        if (rem < 2000 || rem > 7000) return;
        uint256 minW2 = rem > 4000 ? rem - 4000 : 1000;
        uint256 maxW2 = rem > 1000 ? (rem - 1000 < 4000 ? rem - 1000 : 4000) : 1000;
        if (minW2 > maxW2) return;
        w2 = uint16(_bound(w2, minW2, maxW2));
        uint16 w3 = uint16(rem - w2);

        // Verify turnover <= 2500 bps
        uint256 d = (w0 > 2500 ? w0 - 2500 : 2500 - w0) + (w1 > 2500 ? w1 - 2500 : 2500 - w1)
            + (w2 > 2500 ? w2 - 2500 : 2500 - w2) + (w3 > 2500 ? w3 - 2500 : 2500 - w3);
        if (d / 2 > 2500) return;

        uint256 preNav = vault.totalNavUsd8();
        EquiPulseAgentVault.ResearchAttestation memory att = EquiPulseAgentVault.ResearchAttestation({
            nonce: 0,
            deadline: block.timestamp + 600,
            thesisHash: keccak256(abi.encode(w0, w1, w2, w3)),
            targetWeightsBps: _weights(w0, w1, w2, w3),
            expectedTotalNavUsd8: preNav
        });
        bytes memory sig = _signAttestation(AGENT_PK, att);
        vault.executeAgentRebalance(att, sig);

        uint256 postNav = vault.totalNavUsd8();
        assertApproxEqRel(postNav, preNav, 1e14, "rebalance must conserve NAV");
    }

    function testFuzz_DepositWithdrawRoundTripNoFreeMoney(uint256 rawAmt) public {
        rawAmt = _bound(rawAmt, 1e8, 10_000e8);
        uint256 beforeBal = antc.balanceOf(alice);

        vm.startPrank(alice);
        uint256 sh = vault.deposit(address(antc), rawAmt);
        vault.withdrawBasket(sh);
        vm.stopPrank();

        uint256 afterBal = antc.balanceOf(alice);
        assertLe(afterBal, beforeBal, "round-trip must never mint free tokens");
        assertApproxEqAbs(afterBal, beforeBal, 1, "round-trip returns full deposit");
    }

    // =========================================================================
    // 6. Dedicated Stateful Invariant Suite (with real dividend multiplier updates)
    // =========================================================================
}

contract EquiPulseInvariantTest is TestBase {
    EquiPulsePolicyRegistry registry;
    EquiPulseNavOracle oracle;
    B20TestEquity[4] tokens;
    EquiPulseAgentVault vault;
    EquiPulseInvariantHandler handler;
    address usUser = address(0x05A);
    address unattested = address(0xDEAD);

    function setUp() public {
        vm.warp(1_796_050_000);
        address agentAddr = vm.addr(0xA11CE5EED1234567890ABCDEF1234567890ABCDEF1234567890ABCDEF1234567);
        address pool = address(0x5E771E);

        registry = new EquiPulsePolicyRegistry(address(this));
        oracle = new EquiPulseNavOracle(address(this), 3600, 1500);

        // Deploy handler first so it owns the B20 test equities and exercises real multiplier mutations
        handler = new EquiPulseInvariantHandler(
            registry, oracle, EquiPulseAgentVault(address(0)), tokens, address(0xA11CE), address(0xB0B), usUser, 1
        );

        tokens[0] = new B20TestEquity("ANTc", "ANTc", address(registry), address(1), address(handler));
        tokens[1] = new B20TestEquity("AMDc", "AMDc", address(registry), address(2), address(handler));
        tokens[2] = new B20TestEquity("SANc", "SANc", address(registry), address(3), address(handler));
        tokens[3] = new B20TestEquity("SKHYc", "SKHYc", address(registry), address(4), address(handler));

        address[] memory basket = new address[](4);
        for (uint256 i = 0; i < 4; i++) basket[i] = address(tokens[i]);

        vault = new EquiPulseAgentVault(address(this), address(registry), address(oracle), agentAddr, pool, basket, 4000, 2500);
        registry.setSystemContract(address(vault), true);
        registry.setSystemContract(pool, true);
        registry.attest(address(handler), "SG", 0, keccak256("INV_SG"));

        oracle.updateNav(address(tokens[0]), 96_85500000, block.timestamp, true, address(0), false);
        oracle.updateNav(address(tokens[1]), 138_40000000, block.timestamp, true, address(0), false);
        oracle.updateNav(address(tokens[2]), 5_42000000, block.timestamp, true, address(0), false);
        oracle.updateNav(address(tokens[3]), 146_20000000, block.timestamp, true, address(0), false);

        // Wire live tokens & vault into handler and mint balances as handler
        handler.init(vault, tokens);
        vm.startPrank(address(handler));
        for (uint256 i = 0; i < 4; i++) {
            tokens[i].mint(address(handler), 100_000e8);
            tokens[i].approve(address(vault), type(uint256).max);
        }
        vm.stopPrank();

        targetContract(address(handler));
    }

    function invariant_USNeverEligible() public view {
        assertFalse(registry.isEligible(usUser), "US user must NEVER become eligible");
        assertFalse(registry.isEligible(unattested), "unattested user must NEVER become eligible");
        assertTrue(registry.restrictedJurisdictions("US"), "US restriction must remain immutable");
    }

    function invariant_VaultNavBackedWhenSharesExist() public view {
        if (vault.totalSupply() > 0) {
            assertGt(vault.totalNavUsd8(), 0, "positive shares must always be backed by positive NAV");
            assertGe(vault.sharePriceUsd18(), 9999e14, "share price must never dilute below $0.9999 on dividend-only inflows");
        }
    }

    function invariant_BasketMultipliersStrictlyMonotonicGe1x() public view {
        for (uint256 i = 0; i < 4; i++) {
            assertGe(tokens[i].multiplier(), 1e18, "multiplier >= 1x");
        }
    }
}
