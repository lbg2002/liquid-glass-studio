// Offline NS-01 receiving gate model. Never opens network, Bluetooth or files.
// Evidence booleans describe verified prerequisites; do not populate from peer claims.
#[derive(Default)]
struct Evidence {
    user_approved_join: bool,
    isolated_interface_verified: bool,
    independently_authenticated_peer: bool,
    authenticated_file_manifest: bool,
    user_approved_exact_request: bool,
}
#[derive(Debug,PartialEq)]
enum Gate { BlockUnapprovedJoin, BlockNetworkIsolation, BlockPeerIdentity, BlockManifest, BlockRequest, ReadyForImplementation }
fn gate(e: &Evidence) -> Gate {
    if !e.user_approved_join { return Gate::BlockUnapprovedJoin; }
    if !e.isolated_interface_verified { return Gate::BlockNetworkIsolation; }
    if !e.independently_authenticated_peer { return Gate::BlockPeerIdentity; }
    if !e.authenticated_file_manifest { return Gate::BlockManifest; }
    if !e.user_approved_exact_request { return Gate::BlockRequest; }
    Gate::ReadyForImplementation
}
fn main() {
    // Current Cattysend public source has no independently verified peer or authenticated manifest.
    // No override, no external inputs or network operations in this executable.
    assert_eq!(gate(&Evidence::default()), Gate::BlockUnapprovedJoin);
    println!("NS01_RECEIVER_BLOCKED: no authorized isolated direct-network session or externally verified peer");
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn current_public_protocol_gates_fail_even_after_consent() {
        let e = Evidence { user_approved_join:true,isolated_interface_verified:true,user_approved_exact_request:true,..Default::default() };
        assert_eq!(gate(&e), Gate::BlockPeerIdentity);
    }
    #[test] fn identity_is_not_manifest() {
        let e = Evidence { user_approved_join:true,isolated_interface_verified:true,independently_authenticated_peer:true,user_approved_exact_request:true,..Default::default() };
        assert_eq!(gate(&e), Gate::BlockManifest);
    }
    #[test] fn every_prerequisite_is_required() {
        for absent in 0..5 {
            let e=Evidence {user_approved_join:absent!=0,isolated_interface_verified:absent!=1,independently_authenticated_peer:absent!=2,authenticated_file_manifest:absent!=3,user_approved_exact_request:absent!=4};
            assert_ne!(gate(&e),Gate::ReadyForImplementation);
        }
    }
    #[test] fn synthetic_full_evidence_only() {
        let e=Evidence {user_approved_join:true,isolated_interface_verified:true,independently_authenticated_peer:true,authenticated_file_manifest:true,user_approved_exact_request:true};
        assert_eq!(gate(&e),Gate::ReadyForImplementation);
    }
}
