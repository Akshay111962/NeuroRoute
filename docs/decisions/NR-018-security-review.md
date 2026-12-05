# NR-018 security review · partial

The verifier accepts JWT identifiers of 1–256 visible ASCII characters. This is a local input limit. An identifier is neither an authorization grant nor replay prevention.

Following [RFC 6750 §3](https://www.rfc-editor.org/rfc/rfc6750.html#section-3), a rejected bearer token receives HTTP 401 with `invalid_token`. An approved client missing a required scope receives HTTP 403 with `insufficient_scope`. An unapproved client gets a generic 403. Missing or ambiguous credentials retain the NR-017 bare challenge. Error responses never interpolate claims.

Remote mode still exposes only the two NR-017 health routes. Business access must remain closed until ownership and storage controls pass integration testing.
