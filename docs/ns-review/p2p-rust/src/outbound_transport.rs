//! Checks coherent per-session evidence for two accepted outbound TLS streams.
//! No listener, networking, BlueZ or kernel operation. A future trusted owned
//! GO backend must implement authenticated evidence from the actual accepted FD
//! and independently authenticated selected LE peer. Merely knowing source IP,
//! MAC, Device1.Paired or remote GATT flags is not a proof. No live backend.
use std::{
    net::Ipv4Addr,
    time::{Duration, Instant},
};
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    Unarmed,
    Expired,
    Mismatch,
    Replay,
    Order,
}
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Purpose {
    WebSocket,
    Download,
}
/// All opaque IDs are minted/bound by the trusted owner, never supplied by a
/// remote STATUS, by a filename, or inferred from a network address.
#[derive(Clone, Copy)]
pub struct Binding {
    pub generation: [u8; 32],
    pub selected_peer: [u8; 32],
    pub ifindex: u32,
    pub local: Ipv4Addr,
    pub peer: Ipv4Addr,
    pub port: u16,
}
/// Independent live backend evidence contract. `link_authenticated` must be
/// actual authenticated/encrypted LE identity linked to this exact isolated
/// group; `unique_station` must be actual current station count / ownership;
/// `socket_bound` from kernel accepted FD, not remote packet fields. No real
/// implementation in this prototype; synthetic tests exercise coherence.
#[derive(Clone, Copy)]
pub struct Evidence {
    pub binding: Binding,
    pub stream_id: u64,
    pub link_authenticated: bool,
    pub unique_station: bool,
    pub socket_bound: bool,
    pub group_owner: bool,
    pub no_foreign_route: bool,
}
/// No default implementation. Trusted listener must bind ONLY the verified
/// GO local address + interface, no wildcard, no system shared service. The
/// same authenticated GO lease must provide both streams; cancel or ownership
/// loss closes all sockets before rollback. It must apply bounded I/O timeouts.
pub trait AuthenticatedListener<S> {
    fn inspect(&self, stream: &S) -> Option<Evidence>;
    fn lease_alive(&self, binding: &Binding) -> bool;
}
pub struct Gate {
    binding: Binding,
    deadline: Instant,
    ws: Option<u64>,
    download: Option<u64>,
}
impl Gate {
    pub fn new(
        binding: Binding,
        approved_local_file_and_peer: bool,
        independent_transport_verified: bool,
        deadline: Instant,
    ) -> Result<Self, Error> {
        if !approved_local_file_and_peer || !independent_transport_verified {
            return Err(Error::Unarmed);
        }
        if binding.ifindex <= 1
            || binding.port == 0
            || binding.local == binding.peer
            || !binding.local.is_private()
            || !binding.peer.is_private()
            || binding.generation == [0; 32]
            || binding.selected_peer == [0; 32]
        {
            return Err(Error::Mismatch);
        }
        let remaining = deadline
            .checked_duration_since(Instant::now())
            .ok_or(Error::Expired)?;
        if remaining.is_zero() || remaining > Duration::from_secs(180) {
            return Err(Error::Expired);
        }
        Ok(Self {
            binding,
            deadline,
            ws: None,
            download: None,
        })
    }
    pub fn authorize<S>(
        &mut self,
        role: Purpose,
        stream: &S,
        listener: &impl AuthenticatedListener<S>,
    ) -> Result<(), Error> {
        if Instant::now() >= self.deadline {
            return Err(Error::Expired);
        }
        if !listener.lease_alive(&self.binding) {
            return Err(Error::Unarmed);
        }
        let e = listener.inspect(stream).ok_or(Error::Unarmed)?;
        let b = e.binding;
        let a = self.binding;
        if b.generation != a.generation
            || b.selected_peer != a.selected_peer
            || b.ifindex != a.ifindex
            || b.local != a.local
            || b.peer != a.peer
            || b.port != a.port
            || !e.link_authenticated
            || !e.unique_station
            || !e.socket_bound
            || !e.group_owner
            || !e.no_foreign_route
            || e.stream_id == 0
        {
            return Err(Error::Mismatch);
        }
        if self.ws == Some(e.stream_id) || self.download == Some(e.stream_id) {
            return Err(Error::Replay);
        }
        match role {
            Purpose::WebSocket if self.ws.is_none() => self.ws = Some(e.stream_id),
            Purpose::Download if self.ws.is_some() && self.download.is_none() => {
                self.download = Some(e.stream_id)
            }
            _ => return Err(Error::Order),
        }
        Ok(())
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn binding() -> Binding {
        Binding {
            generation: [1; 32],
            selected_peer: [2; 32],
            ifindex: 7,
            local: "192.168.49.1".parse().unwrap(),
            peer: "192.168.49.2".parse().unwrap(),
            port: 32145,
        }
    }
    fn evidence(id: u64) -> Evidence {
        Evidence {
            binding: binding(),
            stream_id: id,
            link_authenticated: true,
            unique_station: true,
            socket_bound: true,
            group_owner: true,
            no_foreign_route: true,
        }
    }
    struct Mock(bool);
    impl AuthenticatedListener<Evidence> for Mock {
        fn inspect(&self, s: &Evidence) -> Option<Evidence> {
            Some(*s)
        }
        fn lease_alive(&self, _: &Binding) -> bool {
            self.0
        }
    }
    fn gate() -> Gate {
        Gate::new(
            binding(),
            true,
            true,
            Instant::now() + Duration::from_secs(30),
        )
        .unwrap()
    }
    #[test]
    fn coherent_two_different_streams_once_only() {
        let mut g = gate();
        assert_eq!(
            g.authorize(Purpose::Download, &evidence(1), &Mock(true)),
            Err(Error::Order)
        );
        assert_eq!(
            g.authorize(Purpose::WebSocket, &evidence(1), &Mock(true)),
            Ok(())
        );
        assert_eq!(
            g.authorize(Purpose::Download, &evidence(1), &Mock(true)),
            Err(Error::Replay)
        );
        assert_eq!(
            g.authorize(Purpose::Download, &evidence(2), &Mock(true)),
            Ok(())
        );
        assert_eq!(
            g.authorize(Purpose::Download, &evidence(3), &Mock(true)),
            Err(Error::Order)
        );
    }
    #[test]
    fn wrong_session_peer_link_and_interface_refused() {
        for n in 0..8 {
            let mut e = evidence(1);
            match n {
                0 => e.binding.generation = [3; 32],
                1 => e.binding.selected_peer = [4; 32],
                2 => e.binding.ifindex = 8,
                3 => e.link_authenticated = false,
                4 => e.unique_station = false,
                5 => e.socket_bound = false,
                6 => e.group_owner = false,
                _ => e.no_foreign_route = false,
            }
            assert_eq!(
                gate().authorize(Purpose::WebSocket, &e, &Mock(true)),
                Err(Error::Mismatch)
            )
        }
        assert_eq!(
            gate().authorize(Purpose::WebSocket, &evidence(1), &Mock(false)),
            Err(Error::Unarmed)
        );
    }
}
