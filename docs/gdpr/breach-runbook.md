# Data Breach Notification Runbook

**Legal basis:** GDPR Art. 33 (notify supervisory authority within
72h) and Art. 34 (notify affected data subjects if high risk).
**Status:** Operational runbook — must exist BEFORE a breach happens.
**Last reviewed:** 2026-12-29

A "personal data breach" under Art. 4(12) is any breach of security
leading to **accidental or unlawful destruction, loss, alteration,
unauthorised disclosure of, or access to** personal data. This
covers ransomware, lost laptops, mis-sent emails, leaked backups,
exposed S3 buckets, an SQL injection on the platform, an office
account being phished — anything that puts member data outside the
tenant's intended boundary.

Two parties act here. The farm is the controller: sections 4 to 6
are its duties. The platform operator is the farm's processor:
sections 2, 3, 7 and 8 are the operator's.

---

## 0. Pre-incident setup (do this NOW)

Incident lead, data-protection contact, competent supervisory
authority and its online breach-report form are recorded per
deployment in the office's access-controlled incident file, not in
this repository. Confirm that file is current at each annual review
of this runbook.

- This runbook printed + filed offline (in case the platform itself
  is the incident)
- The operator's copy has the list of each farm's data-protection
  contact beside it (section 3)

---

## 1. Detect (T+0)

Likely detection paths:

- An operator alert by email: a failed-login burst (`axes.burst`
  from one address, `axes.account_burst` on one login,
  `axes.platform_burst` spread over many) or, with the sign-in
  lockout switched on, a lockout (`account.locked`); a mass
  deletion of member or document rows
  (`audit.mass_delete`); a burst on the deletion endpoints
  (`gdpr.deletion_lodge_burst`, `gdpr.deletion_confirm_burst`); a
  finalized invoice whose hash is missing or no longer matches
  (`invoice.hash_drift`); a super-admin sign-in, a locked super-admin
  account, or a tenant login created or given other roles on the
  super-admin pages, when nobody on the team did it
- Office staff notices content that should not be visible (e.g.
  one tenant's data leaking into another tenant's schema view)
- Backup verification failure
- External notification (a member, a sub-processor, a researcher)

Anyone noticing a potential breach **must** notify the incident
lead within 1 hour. Do not investigate alone, do not delete
evidence, do not "wait until it's confirmed before raising the
flag" — the 72-hour clock has already started.

---

## 2. Triage (T+0 to T+4h)

Incident lead convenes. Establish the facts:

| Question                                            | Answer |
|-----------------------------------------------------|--------|
| What data is involved? (categories + estimated rows)|        |
| How was it exposed?                                 |        |
| When did the exposure start?                        |        |
| When did the exposure end? (or is it ongoing?)      |        |
| Who has accessed the data?                          |        |
| Could the exposure result in harm to the members?   |        |
| Is the platform still vulnerable right now?         |        |

Who signed in, who read personal records and who changed a farm's
settings is in the application's log. On the server it is in the
journal (`docker compose logs backend huey`, or
`sudo journalctl CONTAINER_NAME=<container>` for older entries). An
encrypted copy of each finished day (UTC) is in `backups/logs/` and
under `logs/` on the off-site backup storage; the running day exists on
the server only.

- **The server still runs:** the command that reads a copy is in the
  "App log copy" section of `backups/backup.sh`.
- **The server is lost or can't be trusted:** download
  `logs/app_<YYYYMMDD>.log.gz.gpg` from the Storage Box (SFTP) to another
  machine and run `gpg --decrypt app_<YYYYMMDD>.log.gz.gpg | gunzip`. It
  asks for the `BACKUP_ENCRYPTION_KEY` from the password manager; a day
  from before a change of that key needs the older one.

If still vulnerable → contain before anything else. Loss of
availability is preferable to ongoing exposure of PII. From the
bluntest step down:

- **Everything offline:** on the server, from the repo root,
  `docker compose stop gateway`. Nothing is reachable from outside;
  backend, worker and backups keep running.
  `docker compose start gateway` brings it back.
- **One farm offline:** on the admin host, switch the tenant to
  inactive (asks for a second sign-in step). Every request to that
  farm's address is refused at once. This is a pause, not a
  sign-out: sessions resume when the farm is switched on again, so
  end them first where an account is in doubt.
- **One account out:** set the user to inactive — the farm's admin
  in the user administration, or the operator on the server:

  ```
  docker compose exec backend python manage.py tenant_command shell --schema=<schema>
  ```

  ```python
  from apps.accounts.models import JasminUser
  user = JasminUser.objects.get(email="<address>")
  user.account_status = "inactive"
  user.save()
  ```

  Sign-in, token refresh and every API call of that login stop at
  once, on every device.
- **Every session of every farm ended:** replace
  `DJANGO_SECRET_KEY` (section 7, step 5).

---

## 3. Tell each affected farm (platform operator, T+24h)

When the incident is on the platform's side, the operator is the
processor of every farm on it. The data-processing agreement (§8)
gives the operator **24 hours from becoming aware** to tell each
farm whose data is or may be affected; the farm's own 72 hours
(section 4) start with that notice. Do not wait for the full
picture: send what is known and follow up.

- **Which farms:** every tenant whose schema, backups or mail may
  be affected. If that can't be narrowed down, all of them.
- **Whom:** the farm's data-protection contact; where none is
  recorded, or it holds a name without an address, the farm's own
  address. Both are on the tenant record:

  ```
  docker compose exec backend python manage.py shell
  ```

  ```python
  from apps.shared.tenants.models import Tenant
  [(t.name, t.data_protection_contact, t.email) for t in Tenant.objects.exclude(schema_name="public")]
  ```

  Keep a printed copy of that list with this runbook, in case the
  platform is down.
- **How:** by email from the operator's own mailbox — not through
  the platform when the platform is what was breached — and by
  phone where no one confirms receipt.
- **Record** the time each notice went out in the breach register
  (section 6).

Text of the notice (Art. 33(3) content):

```
Subject: Personal data breach on the jasmin platform — notice under §8 of our data-processing agreement

We are writing as your processor. On <date, time> we became aware of a personal data breach that affects, or may affect, data we process for you.

What happened: <nature of the breach; when it began; whether it has ended>
Whose data, and which: <categories and approximate number of people; categories and approximate number of records>
Likely consequences: <…>
What we have done and will do: <containment so far; next steps>
What you should do now: <e.g. change your mail server's password at your provider; ask your users to set new passwords>
What we don't know yet: <…> — we will write again by <date, time>.
Contact: <name, phone, email>

You are the controller of this data. Whether to report to your supervisory authority (within 72 hours of this notice, Art. 33 GDPR) and to inform the people affected (Art. 34) is your decision; we will supply the facts you need.
```

---

## 4. Notify the supervisory authority (T+72h hard deadline)

Art. 33 obliges notification **within 72 hours of becoming aware**
of a breach, unless the breach is unlikely to result in a risk
to the rights and freedoms of natural persons.

The threshold for "no risk" is genuinely low — when in doubt,
notify. The supervisory authority is generally lenient with
controllers that over-report; they are not lenient with controllers
that hide.

### Required content (Art. 33(3))

- Nature of the breach
- Categories + approximate number of data subjects affected
- Categories + approximate number of records affected
- Likely consequences
- Measures taken or proposed to address the breach and mitigate
  effects
- Name + contact of the DPO or data-protection contact

### How to file

- Most German Landesdatenschutzbehörden have an online form. Use
  the one for the state where the tenant is registered.
- BfDI fallback form fields are a good reference if the state form
  is offline: https://www.bfdi.bund.de/ → "Datenpannen melden".
- Save the submission confirmation PDF.

### If you miss 72 hours

File anyway. Include a justification for the delay (Art. 33(1)
sentence 2). Late filing is a separate, smaller offence than not
filing at all.

---

## 5. Notify affected data subjects (Art. 34)

Required when the breach is **likely to result in a high risk** to
the rights and freedoms of the affected individuals. High risk
includes:

- Financial data exposed (IBAN + account holder is a high-risk pair)
- Authentication credentials exposed
- Combinations that enable identity fraud (name + birth_date +
  address + email)
- Data that could enable physical harm or discrimination

### Notification content

- Plain language, no legalese
- Nature of the breach
- DPO / data-protection contact
- Likely consequences
- Measures taken
- Recommendations for the affected person (e.g. change password,
  monitor bank statements, watch for phishing)

### Channel

- Email to the address on file is typically sufficient
- Send through the platform's normal mail path — the tenant's own mail
  server (`apps/shared/tenants/email_service.py`) — so each send is
  logged in `EmailLog`
- If email itself is the breach surface, fall back to postal
  letter or a banner on the public privacy-policy page

### Exceptions (Art. 34(3))

Notification is NOT required if:
- The data was encrypted with state-of-the-art encryption AND the
  key was not compromised
- Subsequent measures have made the high risk no longer likely to
  materialise
- Notification would require disproportionate effort (then a
  public communication is required instead)

---

## 6. Document in the breach register (Art. 33(5))

The register is required **regardless of whether the breach was
notifiable**. One row per incident.

The register is held in the office's access-controlled document
store, outside this repository.

Per-row schema:

```
| Date detected | Date occurred | Detection path | Data categories | Subjects affected | Notified DPA? | Notified users? | Resolution | Lessons |
```

Each row is immutable once written. Corrections go in a new row
with a `correction-of: <date>` annotation.

---

## 7. Containment & remediation

In parallel with notification:

- Patch the underlying vulnerability
- Replace every credential that may have been exposed, in this
  order. A credential a provider issued is revoked **at the
  provider first**: a new value on the server does not stop the old
  one from working there. The `manage.py` commands run in the
  backend container (`docker compose exec backend python manage.py
  …`); the operations checklist is on the admin host.

| #  | Credential | Revoke or change first at | Then |
|----|------------|---------------------------|------|
| 1  | Linode API token (DNS for the certificates, `certbots/linode.ini`) | Linode Cloud Manager: revoke the token | "Rotate Linode DNS API token" in the operations checklist. Certificates don't renew until the new token is in place |
| 2  | Storage Box SSH key (`backups/storagebox_key`) | the Storage Box: remove the public key from its `.ssh/authorized_keys` and reset the box's password in Hetzner's console | "Rotate off-site backup credentials" in the operations checklist. No backup or log copy leaves the server until the new key is on the box |
| 3  | `BACKUP_ENCRYPTION_KEY` | — | "Rotate BACKUP_ENCRYPTION_KEY" in the operations checklist. Backups and log copies made with the leaked key stay readable to whoever holds key and copy; keep the old key only to restore or read them |
| 4  | Bunny account API key and `BUNNY_ORIGIN_SECRET` | Bunny dashboard: reset the API key | `manage.py rotate_bunny_token` prints the steps for both |
| 5  | `DJANGO_SECRET_KEY` (signs sessions, password-reset links and document links) | — | `manage.py rotate_django_secret`, with one difference: after a leak leave `DJANGO_SECRET_KEY_FALLBACK` **empty**. With the old key as fallback, links forged with it keep working. Every user is signed out, and reset and document links issued before stop working |
| 6  | Database passwords | — | `manage.py rotate_db_password`, once for the app's role and once for the superuser |
| 7  | Redis password | — | "Rotate Redis password" in the operations checklist |
| 8  | `FIELD_ENCRYPTION_KEY` | — | a comma-separated key list: the first key encrypts new writes, all keys are tried on read. Prepend the new key, deploy, run `manage.py rotate_field_encryption` to re-encrypt every stored value, then drop the old key from the prod `.env` and deploy again. Dropping it before that run leaves existing ciphertexts undecryptable. Keep the old key in the password manager, off the server: backups made before that run hold values only it decrypts |
| 9  | `INVOICE_HASH_KEY` | — | set a new key and move the leaked one to `INVOICE_HASH_KEY_FALLBACKS`; without it no invoice sealed so far verifies any more. While the leaked key is a fallback, a forged seal still passes: compare the finalized invoices with a backup from before the incident |
| 10 | The operator's SMTP password (alert mails, `EMAIL_HOST_PASSWORD`) | the mail provider | the prod `.env`, then `docker compose up -d backend huey` and `docker compose restart gateway`. While `KUMA_PUSH_SMTP_URL` is set, `docker compose exec huey python manage.py run_periodic_tasks_now --only=check_alert_mail_login` tries the new login at once. `[FAIL]` means it did not work, and the last line of the traceback below it says why: with `SMTPAuthenticationError` the server refuses the login; with anything else the password may be right (server not reached, certificate, empty setting). Where GlitchTip sends its alerts through the same account, change the password in `GLITCHTIP_EMAIL_URL` too (URL-encoded), then `docker compose up -d --no-deps glitchtip-web` |
| 11 | Each farm's SMTP password | the farm, at its mail provider | `manage.py rotate_email_creds` clears every stored password; an admin of each farm enters its new one under Configuration → Email. Mail of a farm stops until it has |
| 12 | Each farm's HR-system API token | the farm, in its HR system | the farm enters the new token in its configuration |
| 13 | Super-admin passwords | — | `manage.py createsuperadmin --email=<address> --update-if-exists`; empty `DJANGO_SUPERUSER_PASSWORD` in the prod `.env` if it is still set |
| 14 | Friendly Captcha API key (`FRIENDLY_CAPTCHA_SECRET`), where bot protection is on | Friendly Captcha: revoke the key in its dashboard | a new key in the prod `.env`, then the two commands of step 10 |
| 15 | The monitoring's own secrets: `GLITCHTIP_SECRET_KEY` and `GLITCHTIP_DB_PASSWORD` (for this one also `ALTER ROLE glitchtip` in Postgres), the Uptime Kuma push URLs (`KUMA_PUSH_HUEY_URL`, `KUMA_PUSH_BACKUP_URL`, `KUMA_PUSH_SMTP_URL`) and the logins of both UIs | — (both are reachable from the server only) | new values in the prod `.env` and new push URLs in Uptime Kuma, new passwords in each UI, then `docker compose up -d` |

- Sessions: step 5 ends every session of every farm. For one
  login, set the user inactive (section 2); a completed "Forgot
  password" also ends all of that login's sessions.
- Passwords: there is no bulk reset. If password hashes may have
  been exposed, do step 5 and tell the users to set a new password
  through "Forgot password" — the notice to the people affected
  (section 5) carries that instruction. A login that must not be
  used until then is set inactive.

---

## 8. When the breach is a provider's

A provider reports a breach on its side — one of the operator's
(hosting, content delivery network, backup storage, the alert mail
provider, Friendly Captcha) or one of a farm's own (mail provider,
bank, HR system):

- Note when the notice arrived: the operator's 24 hours (section 3)
  and the farm's 72 hours (section 4) start when each becomes
  aware.
- Ask the provider for the Art. 33(3) facts: which data, over which
  period, and whether credentials or keys held with it are
  affected.
- Treat every credential that provider held or could read as
  exposed and replace it (section 7). What each can reach: the
  hosting provider, the server's disks and with them every secret
  on it — all of section 7; the content delivery network, the
  farms' traffic in clear — steps 4 and 5; the backup storage,
  encrypted backups and log copies only — step 2, and step 3 only if the key was
  exposed too; the alert mail provider, the operator's alert mails,
  which can carry record ids and IP addresses — step 10; Friendly
  Captcha, the bot check of the public forms — step 14.
- An operator's provider: the operator tells the farms (section 3).
  A farm's own provider: the farm is the controller and continues
  with section 4; the operator helps with the facts and with steps
  11 and 12.

---

## 9. Post-mortem (T+2 weeks)

Once contained:

1. Write a blameless post-mortem covering: timeline, root cause,
   what worked, what didn't, action items.
2. Convert action items into tracked tickets.
3. Update this runbook if any step was unclear or missing during
   the incident.
4. Append a row to the review schedule below.

---

## 10. Review schedule

| Date       | Reviewer       | Notes                          |
|------------|----------------|--------------------------------|
| 2026-06-02 | Initial draft  | Drawn up before first prod ship|
| 2026-12-29 | Revision       | Farm notice within 24 hours, real containment commands, one ordered credential list, provider-side incidents |
