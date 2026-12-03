import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { passwordRequirementsError } from "../lib/password-requirements.ts";

test("a 64-character password passes the registration check", () => {
  assert.equal(passwordRequirementsError("a".repeat(64)), null);
});

test("a 65-character password is rejected before submit", () => {
  assert.equal(
    passwordRequirementsError("a".repeat(65)),
    "Password must be at most 64 characters."
  );
});

test("the password field does not truncate input at 64 characters", () => {
  const source = readFileSync(
    new URL("./register-form.tsx", import.meta.url),
    "utf8"
  );
  const start = source.indexOf('id="password"');
  const passwordField = source.slice(start, source.indexOf("/>", start));

  assert.ok(passwordField.includes('id="password"'));
  assert.doesNotMatch(passwordField, /maxLength/);
  assert.match(source, /passwordRequirementsError\(password\)/);
});
