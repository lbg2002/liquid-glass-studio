//! Source-derived offline policy model of BlueZ 5.85 GATT delivery.
//! Not a test of the actual kernel, BlueZ, phone or radio.
#[derive(PartialEq, Eq, Debug)]
enum Callback {
    InternalPrepare,
    EmptyPrepareAuthorization,
    FinalValue,
}
#[derive(PartialEq, Eq, Debug)]
enum Reply {
    StackInternal,
    AppControlsResponse,
    MayReplyBeforeApp,
}
fn phase(
    is_prepare: bool,
    authorize_flag: bool,
    already_trusted: bool,
    already_prepared: bool,
) -> Callback {
    if !is_prepare {
        Callback::FinalValue
    } else if authorize_flag && !already_trusted && !already_prepared {
        Callback::EmptyPrepareAuthorization
    } else {
        Callback::InternalPrepare
    }
}
fn reply(c: Callback, advertises_write_without_response: bool) -> Reply {
    if c == Callback::InternalPrepare {
        Reply::StackInternal
    } else if advertises_write_without_response {
        Reply::MayReplyBeforeApp
    } else {
        Reply::AppControlsResponse
    }
}
#[test]
fn g4_flags_do_not_request_prepare_authorization() {
    let c = phase(true, false, false, false);
    assert_eq!(c, Callback::InternalPrepare);
    assert_eq!(reply(c, true), Reply::StackInternal);
    assert_eq!(
        reply(phase(false, false, false, false), true),
        Reply::MayReplyBeforeApp
    );
}
#[test]
fn separate_transport_authorization_is_not_final_write_acceptance() {
    assert_eq!(
        reply(phase(true, true, false, false), false),
        Reply::AppControlsResponse
    );
    assert_eq!(phase(true, true, false, true), Callback::InternalPrepare);
    assert_eq!(phase(false, true, false, true), Callback::FinalValue);
    assert_eq!(
        reply(Callback::FinalValue, false),
        Reply::AppControlsResponse
    );
}
#[test]
fn trusted_existing_device_does_not_trigger_application_prepare_check() {
    assert_eq!(phase(true, true, true, false), Callback::InternalPrepare);
}

#[derive(Debug, PartialEq, Eq, PartialOrd, Ord, Clone, Copy)]
enum LinkSecurity {
    Low,
    Medium,
    High,
    Fips,
}
#[derive(Debug, PartialEq, Eq)]
enum Permission {
    Allowed,
    InsufficientEncryption,
    InsufficientAuthentication,
}
fn permission(actual: LinkSecurity, required: LinkSecurity) -> Permission {
    if actual >= required {
        Permission::Allowed
    } else if required >= LinkSecurity::High {
        Permission::InsufficientAuthentication
    } else {
        Permission::InsufficientEncryption
    }
}
#[test]
fn authenticated_attribute_does_not_accept_just_encryption() {
    assert_eq!(
        permission(LinkSecurity::Low, LinkSecurity::Medium),
        Permission::InsufficientEncryption
    );
    assert_eq!(
        permission(LinkSecurity::Medium, LinkSecurity::High),
        Permission::InsufficientAuthentication
    );
    assert_eq!(
        permission(LinkSecurity::High, LinkSecurity::High),
        Permission::Allowed
    );
    assert_eq!(
        permission(LinkSecurity::High, LinkSecurity::Fips),
        Permission::InsufficientAuthentication
    );
}
#[test]
fn even_high_security_link_needs_independent_authenticated_transfer_binding() {
    fn can_receive(
        link: LinkSecurity,
        independently_bound_tls: bool,
        auth_manifest: bool,
        explicit_request: bool,
    ) -> bool {
        link >= LinkSecurity::High && independently_bound_tls && auth_manifest && explicit_request
    }
    assert!(!can_receive(LinkSecurity::Fips, false, true, true));
    assert!(!can_receive(LinkSecurity::Fips, true, false, true));
    assert!(!can_receive(LinkSecurity::Fips, true, true, false));
    assert!(!can_receive(LinkSecurity::Medium, true, true, true));
    assert!(can_receive(LinkSecurity::Fips, true, true, true)); // abstract prerequisites, not actual release.
}
