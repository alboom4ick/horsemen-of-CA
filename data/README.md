# data/

`university_domains.json` maps an email domain to `[institution name, country code]`. It is generated from the
[Hipo university-domains-list](https://github.com/Hipo/university-domains-list) (MIT License, © Hipo) and used by
`verification.py` to recognise university email addresses.

`disposable_domains.txt` lists throwaway-inbox domains (mailinator.com, guerrillamail.com, temp-mail.org …), one per
line. It is `disposable_email_blocklist.conf` from the
[disposable-email-domains](https://github.com/disposable-email-domains/disposable-email-domains) project (CC0 1.0,
public domain), downloaded 2026-11-29. `verification.classify` refuses these domains and their subdomains like free
mail providers. To refresh it, download that file again over this one.
