# Test fixtures

- `secure_link_v1.json` — pinned copy of
  `LucasMed/cubesat-obc/docs/protocol/test-vectors/secure_link_v1.json`
  (Secure Link v1 S0 contract, merged in dev commit `3ce4042`/PR #100 era).
  The ground-station tests verify HKDF/AEAD/envelope bytes against this exact
  file; update the copy together with the protocol version.
