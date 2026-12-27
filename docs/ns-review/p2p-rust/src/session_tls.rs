//! User-confirmed ephemeral certificate pin for isolated native sharing
//! experiments. Not an Honor identity verifier. No network creation, no trust
//! persistence, no implicit acceptance; callers own endpoint authorization and
//! stream deadlines. An unconfirmed discovery handshake is always rejected.
use openssl::{
    asn1::Asn1Time,
    sha::sha256,
    ssl::{SslConnector, SslMethod, SslStream, SslVerifyMode, SslVersion},
    x509::{X509, store::X509StoreBuilder, verify::X509VerifyFlags},
};
use std::{
    io::{Read, Write},
    sync::{Arc, Mutex},
    time::{Duration, Instant},
};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Error {
    Invalid,
    NotConfirmed,
    Expired,
    Tls,
    NoPresentedLeaf,
}
type Result<T> = std::result::Result<T, Error>;
const MAX_DER: usize = 16384;
const MAX_SESSION: Duration = Duration::from_secs(180);

pub struct PresentedLeaf {
    der: Vec<u8>,
    observed: Instant,
}
impl PresentedLeaf {
    /// Public digest only; never treat this first observation as known identity.
    pub fn fingerprint(&self) -> [u8; 32] {
        sha256(&self.der)
    }
    pub fn confirm(self, approved: bool, expected: [u8; 32]) -> Result<SessionPin> {
        if !approved || expected != self.fingerprint() {
            return Err(Error::NotConfirmed);
        }
        if self.observed.elapsed() >= MAX_SESSION {
            return Err(Error::Expired);
        }
        SessionPin::new(self.der, expected, self.observed)
    }
}
/// A handshake that **never succeeds** and never sends application data. Only
/// the presented leaf is returned for a separate human risk/identity decision.
/// The caller must already be authorized to use this exact isolated stream.
pub fn observe_reject<S: Read + Write>(stream: S) -> Result<PresentedLeaf> {
    let observed = Instant::now();
    let seen = Arc::new(Mutex::new(None));
    let copy = Arc::clone(&seen);
    let mut b = SslConnector::builder(SslMethod::tls_client()).map_err(|_| Error::Tls)?;
    b.set_min_proto_version(Some(SslVersion::TLS1_2))
        .map_err(|_| Error::Tls)?;
    b.set_verify_callback(SslVerifyMode::PEER, move |_, ctx| {
        if ctx.error_depth() == 0 {
            if let Some(der) = ctx
                .current_cert()
                .and_then(|x| x.to_der().ok())
                .filter(|d| d.len() <= MAX_DER)
            {
                if let Ok(mut cell) = copy.lock() {
                    *cell = Some(der)
                }
            }
        }
        false
    });
    let cfg = b.build().configure().map_err(|_| Error::Tls)?;
    // A synthetic name for first observation only; verify callback always fails.
    if cfg.connect("unconfirmed.local", stream).is_ok() {
        return Err(Error::Tls);
    }
    let der = seen
        .lock()
        .map_err(|_| Error::Tls)?
        .take()
        .ok_or(Error::NoPresentedLeaf)?;
    Ok(PresentedLeaf { der, observed })
}
pub struct SessionPin {
    cert: X509,
    digest: [u8; 32],
    observed: Instant,
}
impl SessionPin {
    fn new(der: Vec<u8>, digest: [u8; 32], observed: Instant) -> Result<Self> {
        if der.is_empty() || der.len() > MAX_DER || sha256(&der) != digest {
            return Err(Error::Invalid);
        }
        let cert = X509::from_der(&der).map_err(|_| Error::Invalid)?;
        if cert.to_der().map_err(|_| Error::Invalid)? != der {
            return Err(Error::Invalid);
        }
        let now = Asn1Time::days_from_now(0).map_err(|_| Error::Invalid)?;
        if cert.not_before() > now.as_ref() || cert.not_after() < now.as_ref() {
            return Err(Error::Expired);
        }
        Ok(Self {
            cert,
            digest,
            observed,
        })
    }
    /// Independently supplied exact certificate and fingerprint (e.g. verified
    /// by a real user comparison). An explicit false decision always fails.
    pub fn from_confirmed_certificate(
        der: Vec<u8>,
        digest: [u8; 32],
        approved: bool,
    ) -> Result<Self> {
        if !approved {
            return Err(Error::NotConfirmed);
        }
        Self::new(der, digest, Instant::now())
    }
    pub fn fingerprint(&self) -> [u8; 32] {
        self.digest
    }
    pub fn remaining(&self) -> Result<Duration> {
        MAX_SESSION
            .checked_sub(self.observed.elapsed())
            .filter(|v| !v.is_zero())
            .ok_or(Error::Expired)
    }
    /// Establish actual TLS with exact certificate as the sole local trust
    /// anchor, mandatory PEER verification and verified leaf pin. No system
    /// roots, no CERT_NONE. Name comparison is replaced *only* by exact pin.
    /// Both WSS and HTTPS must call this same ephemeral object on fresh streams.
    pub fn connect<S: Read + Write>(&self, stream: S) -> Result<SslStream<S>> {
        self.remaining()?;
        let mut store = X509StoreBuilder::new().map_err(|_| Error::Tls)?;
        store.add_cert(self.cert.clone()).map_err(|_| Error::Tls)?;
        store
            .set_flags(X509VerifyFlags::PARTIAL_CHAIN)
            .map_err(|_| Error::Tls)?;
        let mut b = SslConnector::builder(SslMethod::tls_client()).map_err(|_| Error::Tls)?;
        b.set_min_proto_version(Some(SslVersion::TLS1_2))
            .map_err(|_| Error::Tls)?;
        b.set_verify_cert_store(store.build())
            .map_err(|_| Error::Tls)?;
        let expected = self.digest;
        b.set_verify_callback(SslVerifyMode::PEER, move |ok, ctx| {
            ok && (ctx.error_depth() != 0
                || ctx
                    .current_cert()
                    .and_then(|c| c.to_der().ok())
                    .is_some_and(|d| sha256(&d) == expected))
        });
        let mut cfg = b.build().configure().map_err(|_| Error::Tls)?;
        cfg.set_verify_hostname(false); // exact leaf pin replaces hostname
        cfg.set_use_server_name_indication(false);
        let tls = cfg
            .connect("session-pin.local", stream)
            .map_err(|_| Error::Tls)?;
        self.remaining()?;
        if !tls
            .ssl()
            .peer_certificate()
            .and_then(|c| c.to_der().ok())
            .is_some_and(|d| sha256(&d) == self.digest)
        {
            return Err(Error::Tls);
        }
        Ok(tls)
    }
}
