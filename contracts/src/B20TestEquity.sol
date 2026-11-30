// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {EquiPulsePolicyRegistry} from "./EquiPulsePolicyRegistry.sol";

/// @title B20TestEquity
/// @notice Base Sepolia mirror of Base's B20 tokenized stock standard:
///         8 decimals, corporate-action `multiplier` (1e18 precision), `effectiveBalanceOf`,
///         pause control, and on-chain PolicyRegistry compliance transfer hook.
contract B20TestEquity {
    uint8 public constant decimals = 8;
    uint256 public constant MULTIPLIER_PRECISION = 1e18;

    string public name;
    string public symbol;
    address public owner;
    EquiPulsePolicyRegistry public immutable policyRegistry;
    address public immutable mainnetReference;

    uint256 public multiplier = MULTIPLIER_PRECISION;
    bool public paused;
    uint256 public totalSupply;

    mapping(address => uint256) public balanceOf;
    mapping(address => mapping(address => uint256)) public allowance;

    event Transfer(address indexed from, address indexed to, uint256 value);
    event Approval(address indexed owner, address indexed spender, uint256 value);
    event MultiplierUpdated(
        uint256 indexed oldMultiplier,
        uint256 indexed newMultiplier,
        string reason,
        uint256 timestamp
    );
    event PausedStateChanged(bool paused);

    error OnlyOwner();
    error ZeroAddress();
    error TokenPaused();
    error InvalidMultiplier();
    error InsufficientBalance();
    error InsufficientAllowance();

    modifier onlyOwner() {
        if (msg.sender != owner) revert OnlyOwner();
        _;
    }

    constructor(
        string memory _name,
        string memory _symbol,
        address _policyRegistry,
        address _mainnetReference,
        address _owner
    ) {
        if (_policyRegistry == address(0) || _owner == address(0)) revert ZeroAddress();
        name = _name;
        symbol = _symbol;
        policyRegistry = EquiPulsePolicyRegistry(_policyRegistry);
        mainnetReference = _mainnetReference;
        owner = _owner;
    }

    /// @notice Multiplier-adjusted effective share balance (8 decimals).
    function effectiveBalanceOf(address account) public view returns (uint256) {
        return (balanceOf[account] * multiplier) / MULTIPLIER_PRECISION;
    }

    /// @notice Multiplier-adjusted effective total supply (8 decimals).
    function effectiveTotalSupply() external view returns (uint256) {
        return (totalSupply * multiplier) / MULTIPLIER_PRECISION;
    }

    /// @notice Updates the B20 corporate-action multiplier (e.g. dividend reinvestment 1.01057e18 or 2:1 split 2e18).
    function applyMultiplier(uint256 newMultiplier, string calldata reason) external onlyOwner {
        if (newMultiplier == 0) revert InvalidMultiplier();
        uint256 oldMult = multiplier;
        multiplier = newMultiplier;
        emit MultiplierUpdated(oldMult, newMultiplier, reason, block.timestamp);
    }

    function setPaused(bool _paused) external onlyOwner {
        paused = _paused;
        emit PausedStateChanged(_paused);
    }

    function mint(address to, uint256 rawAmount) external onlyOwner {
        if (to == address(0)) revert ZeroAddress();
        _beforeTransfer(address(0), to);
        totalSupply += rawAmount;
        balanceOf[to] += rawAmount;
        emit Transfer(address(0), to, rawAmount);
    }

    function burn(address from, uint256 rawAmount) external onlyOwner {
        if (from == address(0)) revert ZeroAddress();
        _beforeTransfer(from, address(0));
        uint256 bal = balanceOf[from];
        if (bal < rawAmount) revert InsufficientBalance();
        unchecked {
            balanceOf[from] = bal - rawAmount;
            totalSupply -= rawAmount;
        }
        emit Transfer(from, address(0), rawAmount);
    }

    function approve(address spender, uint256 amount) external returns (bool) {
        allowance[msg.sender][spender] = amount;
        emit Approval(msg.sender, spender, amount);
        return true;
    }

    function transfer(address to, uint256 amount) external returns (bool) {
        _transfer(msg.sender, to, amount);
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
        _transfer(from, to, amount);
        return true;
    }

    function _transfer(address from, address to, uint256 amount) internal {
        if (to == address(0)) revert ZeroAddress();
        _beforeTransfer(from, to);
        uint256 bal = balanceOf[from];
        if (bal < amount) revert InsufficientBalance();
        unchecked {
            balanceOf[from] = bal - amount;
            balanceOf[to] += amount;
        }
        emit Transfer(from, to, amount);
    }

    function _beforeTransfer(address from, address to) internal view {
        if (paused) revert TokenPaused();
        if (from != address(0)) policyRegistry.requireEligible(from);
        if (to != address(0)) policyRegistry.requireEligible(to);
    }
}
