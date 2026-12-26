//! Protocol-neutral routing contract for a future LiquidSend dual-adapter service.
//! Native gate is closed and cannot be overridden by external input. No IO or worker.
//! Legacy LocalSend 'protocol=https' remains a wire scheme, not a transport selector.
use std::collections::BTreeMap;
#[derive(Debug,Clone,Copy,PartialEq,Eq,PartialOrd,Ord)]
pub enum TransportId { LocalSendV2, NativeNearField }
#[derive(Debug,Clone,Copy,PartialEq,Eq)]
pub enum Mode { Off, Eco, Smart }
#[derive(Debug,Clone,Copy,PartialEq,Eq)]
pub enum Availability { Disabled, Unavailable, Ready, Negotiating, Transferring, Recovering, Error }
#[derive(Debug,Clone,Copy,PartialEq,Eq)]
pub enum Identity { Unverified, SessionVerified, PersistentVerified }

#[derive(Debug,Clone,PartialEq,Eq,PartialOrd,Ord)]
pub struct ScopedPeer {
    pub transport: TransportId,
    pub peer: String,
}
#[derive(Debug,Clone)]
pub struct Device {
    pub key: ScopedPeer,
    pub alias: String,
    pub identity: Identity,
    pub can_send: bool,
    pub can_receive: bool,
    /// Monotonic adapter discovery generation. Caller must not dispatch stale rows.
    pub generation: u64,
}
#[derive(Debug,Clone,Copy,PartialEq,Eq)]
pub struct AdapterStatus { pub mode:Mode, pub availability:Availability, pub generation:u64 }
#[derive(Debug,Clone,Copy,PartialEq,Eq)]
pub enum Block { NotFound, Stale, Disabled, NotReady, UnsupportedDirection, NoVerifiedIdentity }
#[derive(Debug,Clone,Copy,PartialEq,Eq)]
pub enum Destination { LocalSendWorker, NativeWorker }

// Only the acceptance workflow, not a settings / peer entry, can change this constant.
const NATIVE_REAL_ACCEPTANCE_PASSED:bool = false;
pub struct Registry {
    adapters:BTreeMap<TransportId,AdapterStatus>,
    peers:BTreeMap<ScopedPeer,Device>,
}
impl Default for Registry {
    fn default()->Self { Self::new() }
}
impl Registry {
    pub fn new()->Self {
        let mut adapters=BTreeMap::new();
        for id in [TransportId::LocalSendV2,TransportId::NativeNearField] {
            adapters.insert(id,AdapterStatus{mode:Mode::Off,availability:Availability::Disabled,generation:0});
        }
        Self{adapters,peers:BTreeMap::new()}
    }
    pub fn set_status(&mut self, id:TransportId, mut status:AdapterStatus) {
        let previous=self.adapters.get(&id).unwrap();
        if status.generation<previous.generation { return; }
        if id==TransportId::NativeNearField&&!NATIVE_REAL_ACCEPTANCE_PASSED {
            status.mode=Mode::Off;
            status.availability=Availability::Disabled;
        }
        if status.mode==Mode::Off { status.availability=Availability::Disabled; }
        self.peers.retain(|key,d| key.transport!=id||d.generation==status.generation);
        self.adapters.insert(id,status);
    }
    pub fn observe(&mut self, d:Device)->bool {
        let Some(status)=self.adapters.get(&d.key.transport) else { return false; };
        if d.generation!=status.generation || d.key.peer.is_empty() || d.key.peer.len()>256 || d.alias.len()>256 { return false; }
        self.peers.insert(d.key.clone(),d);
        true
    }
    pub fn status(&self,id:TransportId)->AdapterStatus { self.adapters[&id] }
    pub fn devices(&self)->impl Iterator<Item=&Device> { self.peers.values() }
    pub fn device_projection(&self,d:&Device)->serde_json::Value {
        let s=self.status(d.key.transport);
        let ready=s.mode!=Mode::Off&&s.availability==Availability::Ready;
        let transport=match d.key.transport {
            TransportId::LocalSendV2=>"localsend-v2", TransportId::NativeNearField=>"native-near-field",
        };
        let mut value=serde_json::json!({
            "transport_id":transport,"scoped_peer_id":d.key.peer,"alias":d.alias,
            "generation":d.generation,"available":ready,
            "can_send":ready&&d.can_send,"can_receive":ready&&d.can_receive,
            "identity_verification":match d.identity {
                Identity::Unverified=>"unverified", Identity::SessionVerified=>"session", Identity::PersistentVerified=>"persistent",
            }
        });
        // An existing LocalSend-facing HTTPS schema is preserved; no invented HTTPS on native devices.
        if d.key.transport==TransportId::LocalSendV2 { value["protocol"]="https".into(); }
        value
    }
    pub fn resolve_send(&self,key:&ScopedPeer,generation:u64)->Result<Destination,Block> {
        let s=self.adapters.get(&key.transport).ok_or(Block::NotFound)?;
        if generation!=s.generation { return Err(Block::Stale); }
        if s.mode==Mode::Off { return Err(Block::Disabled); }
        if s.availability!=Availability::Ready { return Err(Block::NotReady); }
        let d=self.peers.get(key).ok_or(Block::NotFound)?;
        if !d.can_send { return Err(Block::UnsupportedDirection); }
        match key.transport {
            TransportId::LocalSendV2=>Ok(Destination::LocalSendWorker),
            TransportId::NativeNearField=>{
                if !NATIVE_REAL_ACCEPTANCE_PASSED { return Err(Block::Disabled); }
                if d.identity==Identity::Unverified { return Err(Block::NoVerifiedIdentity); }
                Ok(Destination::NativeWorker)
            }
        }
    }
    pub fn allow_auto_accept(&self,key:&ScopedPeer,explicitly_trusted:bool)->bool {
        self.adapters.get(&key.transport).is_some_and(|s|s.mode==Mode::Smart&&s.availability==Availability::Ready)
            && explicitly_trusted && self.peers.get(key).is_some_and(|d|d.identity==Identity::PersistentVerified&&d.can_receive)
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    fn key(transport:TransportId)->ScopedPeer { ScopedPeer{transport,peer:"same-device-id".into()} }
    fn ready()->AdapterStatus { AdapterStatus{mode:Mode::Smart,availability:Availability::Ready,generation:1} }
    fn device(transport:TransportId,identity:Identity)->Device {
        Device{key:key(transport),alias:"same name".into(),identity,can_send:true,can_receive:true,generation:1}
    }
    #[test] fn default_native_cannot_be_enabled_by_settings() {
        let mut r=Registry::new(); r.set_status(TransportId::NativeNearField,ready());
        assert_eq!(r.status(TransportId::NativeNearField).mode,Mode::Off);
        r.observe(device(TransportId::NativeNearField,Identity::PersistentVerified));
        assert_eq!(r.resolve_send(&key(TransportId::NativeNearField),1),Err(Block::Disabled));
        assert!(!r.allow_auto_accept(&key(TransportId::NativeNearField),true));
    }
    #[test] fn parallel_devices_not_merged_and_no_fallback() {
        let mut r=Registry::new();
        r.set_status(TransportId::LocalSendV2,ready()); r.set_status(TransportId::NativeNearField,ready());
        r.observe(device(TransportId::LocalSendV2,Identity::Unverified));
        r.observe(device(TransportId::NativeNearField,Identity::Unverified));
        assert_eq!(r.devices().count(),2);
        assert_eq!(r.resolve_send(&key(TransportId::LocalSendV2),1),Ok(Destination::LocalSendWorker));
        assert_eq!(r.resolve_send(&key(TransportId::NativeNearField),1),Err(Block::Disabled));
    }
    #[test] fn legacy_wire_scheme_and_native_capability_are_distinct() {
        let mut r=Registry::new();
        r.set_status(TransportId::LocalSendV2,ready()); r.set_status(TransportId::NativeNearField,ready());
        let local=device(TransportId::LocalSendV2,Identity::Unverified);
        let native=device(TransportId::NativeNearField,Identity::Unverified);
        let a=r.device_projection(&local); let b=r.device_projection(&native);
        assert_eq!(a["protocol"],"https"); assert_eq!(a["transport_id"],"localsend-v2");
        assert!(a["can_send"].as_bool().unwrap());
        assert!(b.get("protocol").is_none()); assert_eq!(b["transport_id"],"native-near-field");
        assert_eq!(b["can_send"],false); assert_eq!(b["available"],false);
    }
    #[test] fn stale_rows_never_retargeted() {
        let mut r=Registry::new(); r.set_status(TransportId::LocalSendV2,ready());
        r.observe(device(TransportId::LocalSendV2,Identity::Unverified));
        r.set_status(TransportId::LocalSendV2,AdapterStatus{generation:2,..ready()});
        assert_eq!(r.resolve_send(&key(TransportId::LocalSendV2),1),Err(Block::Stale));
        assert_eq!(r.resolve_send(&key(TransportId::LocalSendV2),2),Err(Block::NotFound));
        assert!(!r.observe(device(TransportId::LocalSendV2,Identity::Unverified)));
    }
    #[test] fn auto_accept_requires_explicit_and_persistent_identity() {
        let mut r=Registry::new(); r.set_status(TransportId::LocalSendV2,ready());
        for identity in [Identity::Unverified,Identity::SessionVerified,Identity::PersistentVerified] {
            r.observe(device(TransportId::LocalSendV2,identity));
            assert!(!r.allow_auto_accept(&key(TransportId::LocalSendV2),false));
            assert_eq!(r.allow_auto_accept(&key(TransportId::LocalSendV2),true),identity==Identity::PersistentVerified);
        }
    }
}
