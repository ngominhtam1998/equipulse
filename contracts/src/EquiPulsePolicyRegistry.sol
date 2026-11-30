// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @title EquiPulsePolicyRegistry
/// @notice Mirrors Base Mainnet's B20 PolicyRegistry (0x8453000000000000000000000000000000000002),
///         enforcing on-chain Non-US eligible participant attestations for B20 equity tokens and vault shares.
///         US jurisdiction ("US") is permanently restricted at the contract level.
contract EquiPulsePolicyRegistry {
    struct Attestation {
        bool active;
        bytes2 jurisdiction; // ISO-3166-1 alpha-2, e.g. "SG", "GB", "VN", "AE", "CH"
        uint64 attestedAt;
        uint64 expiresAt; // 0 = no expiration
        bytes32 attestationHash;
    }

    bytes2 public constant US_JURISDICTION = "US";
    address public constant BASE_MAINNET_POLICY_REGISTRY = 0x8453000000000000000000000000000000000002;

    address public owner;
    mapping(address => Attestation) public attestations;
    mapping(bytes2 => bool) public restrictedJurisdictions;
    mapping(address => bool) public systemContracts;

    event ParticipantAttested(
        address indexed account,
        bytes2 indexed jurisdiction,
        uint64 expiresAt,
        bytes32 attestationHash
    );
    event ParticipantRevoked(address indexed account, string reason);
    event JurisdictionRestrictionUpdated(bytes2 indexed jurisdiction, bool restricted);
    event SystemContractUpdated(address indexed contractAddr, bool allowed);
    event OwnershipTransferred(address indexed previousOwner, address indexed newOwner);

    error OnlyOwner();
    error ZeroAddress();
    error InvalidJurisdiction();
    error RestrictedJurisdiction(bytes2 jurisdiction);
    error USRestrictionImmutable();
    error NotEligible(address account);

    modifier onlyOwner() {
        if (msg.sender != owner) revert OnlyOwner();
        _;
    }

    constructor(address initialOwner) {
        if (initialOwner == address(0)) revert ZeroAddress();
        owner = initialOwner;
        // Permanently block US jurisdiction on-chain per Base Stocks Maxxing compliance rules
        restrictedJurisdictions[US_JURISDICTION] = true;
        emit JurisdictionRestrictionUpdated(US_JURISDICTION, true);
    }

    function transferOwnership(address newOwner) external onlyOwner {
        if (newOwner == address(0)) revert ZeroAddress();
        emit OwnershipTransferred(owner, newOwner);
        owner = newOwner;
    }

    function setRestrictedJurisdiction(bytes2 jurisdiction, bool restricted) external onlyOwner {
        if (jurisdiction == bytes2(0)) revert InvalidJurisdiction();
        if (jurisdiction == US_JURISDICTION && !restricted) revert USRestrictionImmutable();
        restrictedJurisdictions[jurisdiction] = restricted;
        emit JurisdictionRestrictionUpdated(jurisdiction, restricted);
    }

    function setSystemContract(address contractAddr, bool allowed) external onlyOwner {
        if (contractAddr == address(0)) revert ZeroAddress();
        systemContracts[contractAddr] = allowed;
        emit SystemContractUpdated(contractAddr, allowed);
    }

    /// @notice Attests a Non-US participant for B20 testnet equities and vault access.
    function attest(
        address account,
        bytes2 jurisdiction,
        uint64 expiresAt,
        bytes32 attestationHash
    ) external onlyOwner {
        if (account == address(0)) revert ZeroAddress();
        if (jurisdiction == bytes2(0)) revert InvalidJurisdiction();
        if (jurisdiction == US_JURISDICTION || restrictedJurisdictions[jurisdiction]) {
            revert RestrictedJurisdiction(jurisdiction);
        }

        attestations[account] = Attestation({
            active: true,
            jurisdiction: jurisdiction,
            attestedAt: uint64(block.timestamp),
            expiresAt: expiresAt,
            attestationHash: attestationHash
        });

        emit ParticipantAttested(account, jurisdiction, expiresAt, attestationHash);
    }

    function revoke(address account, string calldata reason) external onlyOwner {
        attestations[account].active = false;
        emit ParticipantRevoked(account, reason);
    }

    function isEligible(address account) public view returns (bool) {
        if (systemContracts[account]) return true;
        Attestation memory a = attestations[account];
        if (!a.active) return false;
        if (a.jurisdiction == US_JURISDICTION || restrictedJurisdictions[a.jurisdiction]) return false;
        if (a.expiresAt != 0 && block.timestamp > a.expiresAt) return false;
        return true;
    }

    function requireEligible(address account) external view {
        if (!isEligible(account)) revert NotEligible(account);
    }
}
