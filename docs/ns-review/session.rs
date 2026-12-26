//! Offline experiment state machine; not a receiver and does not touch any network.
//! Times are elapsed monotonic seconds from trial start, supplied by a trusted caller.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Phase { AwaitJoin, AwaitAuthenticatedOffer, AwaitExactConsent, Eligible, Rejected, Expired }
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Event { ApproveJoin, VerifiedOffer { id: u64 }, ApproveOffer { id: u64 }, Reject, Cancel, Tick }
struct Trial {
    phase: Phase,
    deadline: u64,
    last_time: u64,
    offer: Option<u64>,
    isolated_network: bool,
    authenticated_peer: bool,
    authenticated_manifest: bool,
}
impl Trial {
    fn new(start: u64, isolated_network: bool) -> Self {
        Self { phase: Phase::AwaitJoin, deadline: start.saturating_add(45), last_time: start,
            offer: None, isolated_network, authenticated_peer: false, authenticated_manifest: false }
    }
    fn event(&mut self, now: u64, signal: Event) -> Phase {
        if matches!(self.phase, Phase::Rejected | Phase::Expired) { return self.phase; }
        if now < self.last_time || now >= self.deadline {
            self.phase = Phase::Expired;
        } else if matches!(signal, Event::Reject | Event::Cancel) {
            self.phase = Phase::Rejected;
        } else {
            match (self.phase, signal) {
                (Phase::AwaitJoin, Event::ApproveJoin) if self.isolated_network => {
                    self.phase = Phase::AwaitAuthenticatedOffer;
                    self.deadline = now.saturating_add(45);
                }
                (Phase::AwaitAuthenticatedOffer, Event::VerifiedOffer { id })
                    if self.authenticated_peer && self.authenticated_manifest => {
                    self.offer = Some(id);
                    self.phase = Phase::AwaitExactConsent;
                    self.deadline = now.saturating_add(45);
                }
                (Phase::AwaitExactConsent, Event::ApproveOffer { id })
                    if self.offer == Some(id) => {
                    self.phase = Phase::Eligible;
                    self.deadline = now.saturating_add(10);
                }
                _ => {}
            }
        }
        self.last_time = now;
        if matches!(self.phase, Phase::Rejected | Phase::Expired) { self.offer = None; }
        self.phase
    }
    // One-use synthetic eligibility. No actual file or network side effects.
    fn consume(&mut self, now: u64) -> bool {
        if self.event(now, Event::Tick) != Phase::Eligible { return false; }
        self.phase = Phase::Rejected;
        self.offer = None;
        true
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn no_isolated_route_no_join() {
        let mut t = Trial::new(0, false);
        assert_eq!(t.event(1, Event::ApproveJoin), Phase::AwaitJoin);
    }
    #[test] fn false_peer_not_offer() {
        let mut t = Trial::new(0, true);
        t.event(1, Event::ApproveJoin);
        assert_eq!(t.event(2, Event::VerifiedOffer{id:2}), Phase::AwaitAuthenticatedOffer);
        assert!(!t.consume(3));
    }
    #[test] fn expiry_and_clock_regression_fail_closed() {
        let mut t = Trial::new(5,true);
        assert_eq!(t.event(50, Event::ApproveJoin), Phase::Expired);
        let mut t = Trial::new(5,true);
        assert_eq!(t.event(4, Event::ApproveJoin), Phase::Expired);
    }
    #[test] fn rejection_terminal() {
        let mut t = Trial::new(0,true);
        assert_eq!(t.event(1, Event::Reject), Phase::Rejected);
        assert_eq!(t.event(2, Event::ApproveJoin), Phase::Rejected);
    }
    fn synthetic_offer() -> Trial {
        let mut t = Trial::new(0,true);
        t.event(1, Event::ApproveJoin);
        // Test-only synthetic evidence; no production verifier exists.
        t.authenticated_peer = true; t.authenticated_manifest = true;
        t.event(2, Event::VerifiedOffer{id:8});
        t
    }
    #[test] fn exact_consent_once_only() {
        let mut t = synthetic_offer();
        assert_eq!(t.event(3, Event::ApproveOffer{id:9}), Phase::AwaitExactConsent);
        assert_eq!(t.event(4, Event::ApproveOffer{id:8}), Phase::Eligible);
        assert!(t.consume(5)); assert!(!t.consume(6));
    }
    #[test] fn cancellation_after_consent() {
        let mut t = synthetic_offer();
        t.event(3, Event::ApproveOffer{id:8});
        assert_eq!(t.event(4, Event::Cancel), Phase::Rejected);
        assert!(!t.consume(5));
    }
    #[test] fn unused_authorization_expires() {
        let mut t = synthetic_offer();
        t.event(3, Event::ApproveOffer{id:8});
        assert!(!t.consume(13));
    }
}
