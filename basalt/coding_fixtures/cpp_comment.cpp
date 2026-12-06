#include <chrono>
#include <optional>
#include <string>

enum class ConnState { Idle, Connecting, Connected, Closing, Closed };

class ConnectionStateMachine {
public:
    explicit ConnectionStateMachine(std::chrono::milliseconds timeout)
        : timeout_(timeout) {}

    bool connect() {
        if (state_ != ConnState::Idle && state_ != ConnState::Closed) {
            return false;
        }
        state_ = ConnState::Connecting;
        elapsed_ = std::chrono::milliseconds(0);
        return true;
    }

    void on_connected() {
        if (state_ == ConnState::Connecting) {
            state_ = ConnState::Connected;
            retries_ = 0;
        }
    }

    std::optional<ConnState> tick(std::chrono::milliseconds delta) {
        if (state_ != ConnState::Connecting) {
            return std::nullopt;
        }
        elapsed_ += delta;
        if (elapsed_ < timeout_) {
            return std::nullopt;
        }
        ++retries_;
        state_ = retries_ >= kMaxRetries ? ConnState::Closed : ConnState::Idle;
        return state_;
    }

    void close() {
        if (state_ == ConnState::Connected) {
            state_ = ConnState::Closing;
        }
        state_ = ConnState::Closed;
    }

    ConnState state() const { return state_; }
    int retries() const { return retries_; }

private:
    static constexpr int kMaxRetries = 3;
    ConnState state_ = ConnState::Idle;
    std::chrono::milliseconds timeout_;
    std::chrono::milliseconds elapsed_{0};
    int retries_ = 0;
};
