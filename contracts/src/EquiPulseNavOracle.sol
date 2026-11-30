// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

/// @title EquiPulseNavOracle
/// @notice Chainlink-style NAV oracle for B20 tokenized stocks on Base Sepolia.
///         Stores synced Base Mainnet Chainlink NAV feeds with staleness & deviation guards.
contract EquiPulseNavOracle {
    struct NavFeedData {
        uint80 roundId;
        int256 answer; // 8-decimal USD price per underlying share
        uint256 updatedAt;
        bool marketOpen;
        address mainnetFeed;
        bool configured;
    }

    uint8 public constant decimals = 8;
    uint256 public constant BPS_DENOMINATOR = 10_000;

    address public owner;
    uint256 public maxStaleAge;     // seconds allowed when marketOpen == true
    uint256 public maxDeviationBps; // max single-update price jump without corporate-action override

    mapping(address => NavFeedData) public feeds;
    mapping(address => bool) public authorizedUpdaters;

    event NavUpdated(
        address indexed token,
        uint80 indexed roundId,
        int256 answer,
        uint256 updatedAt,
        bool marketOpen,
        address mainnetFeed,
        bool corporateActionOverride
    );
    event OracleParamsUpdated(uint256 maxStaleAge, uint256 maxDeviationBps);
    event UpdaterAuthorized(address indexed updater, bool allowed);

    error OnlyOwner();
    error UnauthorizedUpdater();
    error ZeroAddress();
    error InvalidNavPrice();
    error FeedNotConfigured(address token);
    error StaleNavFeed(address token, uint256 ageSeconds, uint256 maxAgeSeconds);
    error ExcessivePriceDeviation(address token, uint256 deviationBps, uint256 maxDeviationBps);
    error InvalidTimestamp();

    modifier onlyOwner() {
        if (msg.sender != owner) revert OnlyOwner();
        _;
    }

    modifier onlyUpdater() {
        if (msg.sender != owner && !authorizedUpdaters[msg.sender]) revert UnauthorizedUpdater();
        _;
    }

    constructor(address initialOwner, uint256 _maxStaleAge, uint256 _maxDeviationBps) {
        if (initialOwner == address(0)) revert ZeroAddress();
        owner = initialOwner;
        maxStaleAge = _maxStaleAge;
        maxDeviationBps = _maxDeviationBps;
        authorizedUpdaters[initialOwner] = true;
    }

    function setUpdater(address updater, bool allowed) external onlyOwner {
        if (updater == address(0)) revert ZeroAddress();
        authorizedUpdaters[updater] = allowed;
        emit UpdaterAuthorized(updater, allowed);
    }

    function setParams(uint256 _maxStaleAge, uint256 _maxDeviationBps) external onlyOwner {
        maxStaleAge = _maxStaleAge;
        maxDeviationBps = _maxDeviationBps;
        emit OracleParamsUpdated(_maxStaleAge, _maxDeviationBps);
    }

    /// @notice Syncs a NAV price update (e.g. mirrored from Base Mainnet Chainlink NAV feed).
    function updateNav(
        address token,
        int256 answer,
        uint256 updatedAt,
        bool marketOpen,
        address mainnetFeed,
        bool corporateActionOverride
    ) external onlyUpdater {
        if (token == address(0)) revert ZeroAddress();
        if (answer <= 0) revert InvalidNavPrice();
        if (updatedAt == 0 || updatedAt > block.timestamp + 60) revert InvalidTimestamp();

        NavFeedData storage f = feeds[token];
        if (f.configured && !corporateActionOverride && maxDeviationBps > 0) {
            uint256 prev = uint256(f.answer);
            uint256 curr = uint256(answer);
            uint256 diff = curr > prev ? curr - prev : prev - curr;
            uint256 devBps = (diff * BPS_DENOMINATOR) / prev;
            if (devBps > maxDeviationBps) {
                revert ExcessivePriceDeviation(token, devBps, maxDeviationBps);
            }
        }

        uint80 nextRound = f.roundId + 1;
        f.roundId = nextRound;
        f.answer = answer;
        f.updatedAt = updatedAt;
        f.marketOpen = marketOpen;
        if (mainnetFeed != address(0)) f.mainnetFeed = mainnetFeed;
        f.configured = true;

        emit NavUpdated(token, nextRound, answer, updatedAt, marketOpen, f.mainnetFeed, corporateActionOverride);
    }

    function latestRoundData(address token)
        external
        view
        returns (
            uint80 roundId,
            int256 answer,
            uint256 startedAt,
            uint256 updatedAt,
            uint80 answeredInRound
        )
    {
        NavFeedData memory f = feeds[token];
        if (!f.configured) revert FeedNotConfigured(token);
        return (f.roundId, f.answer, f.updatedAt, f.updatedAt, f.roundId);
    }

    function isStale(address token) public view returns (bool stale, uint256 ageSeconds) {
        NavFeedData memory f = feeds[token];
        if (!f.configured) return (true, type(uint256).max);
        if (block.timestamp > f.updatedAt) {
            ageSeconds = block.timestamp - f.updatedAt;
        }
        stale = f.marketOpen && ageSeconds > maxStaleAge;
    }

    /// @notice Returns validated 8-decimal USD NAV price, reverting if unconfigured, non-positive, or stale while market open.
    function getValidatedPrice(address token)
        external
        view
        returns (uint256 priceUsd8, uint256 updatedAt, bool marketOpen)
    {
        NavFeedData memory f = feeds[token];
        if (!f.configured) revert FeedNotConfigured(token);
        if (f.answer <= 0) revert InvalidNavPrice();

        (bool stale, uint256 ageSeconds) = isStale(token);
        if (stale) revert StaleNavFeed(token, ageSeconds, maxStaleAge);

        return (uint256(f.answer), f.updatedAt, f.marketOpen);
    }
}
