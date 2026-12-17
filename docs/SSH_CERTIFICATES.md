# SSH certificate login for the logger host

With OpenSSH certificates, the Pi trusts a certificate authority (CA) you control instead of a list of individual keys. Any key you sign with the CA can log in until its certificate expires, and you never edit `authorized_keys` again.

The commands below use Windows PowerShell on the client. On macOS or Linux, replace `$env:USERPROFILE\.ssh` with `~/.ssh`.

## 1. Create the CA (once, on your computer)

```powershell
ssh-keygen -t ed25519 -f $env:USERPROFILE\.ssh\user_ca -C "home user CA"
```

Give it a strong passphrase. `user_ca` is the private CA key: whoever holds it can create logins for every machine that trusts it. Keep an offline backup and never copy it to a server.

## 2. Sign your key

```powershell
ssh-keygen -s $env:USERPROFILE\.ssh\user_ca -I "you@desktop" -n pi -V +52w $env:USERPROFILE\.ssh\id_ed25519.pub
```

- `-I`: a label that shows up in the Pi's logs
- `-n pi`: the usernames (principals) the certificate may log in as. Comma-separate several.
- `-V +52w`: valid for 52 weeks. Re-run this command to renew.

This writes `id_ed25519-cert.pub` next to your key. `ssh` picks it up automatically.

## 3. Trust the CA on the Pi

```powershell
scp $env:USERPROFILE\.ssh\user_ca.pub pi@<pi-host>:/tmp/
```

Then on the Pi:

```bash
sudo install -m 644 /tmp/user_ca.pub /etc/ssh/user_ca.pub
echo "TrustedUserCAKeys /etc/ssh/user_ca.pub" | sudo tee /etc/ssh/sshd_config.d/10-user-ca.conf
sudo sshd -t && sudo systemctl restart ssh
```

`sshd -t` checks the configuration first. If it prints an error, fix it before restarting.

## 4. Test before closing your current session

From a new terminal:

```powershell
ssh -v pi@<pi-host> 2>&1 | Select-String "cert|Authenticated"
```

Look for a line showing an `ED25519-CERT` key being offered and accepted, then `Authenticated`. Keep the original SSH session open until this works.

## 5. Optional: remove the old key entry

Once certificate login works, you can delete your key's line from `~/.ssh/authorized_keys` on the Pi, so only CA-signed certificates are accepted.

## Optional: host certificates

Host certificates do the same thing in the other direction: your computer trusts the Pi because a host CA signed its key, which removes the "authenticity of host can't be established" prompt and the "host identification has changed" warning after a re-flash.

```powershell
ssh-keygen -t ed25519 -f $env:USERPROFILE\.ssh\host_ca -C "home host CA"
scp pi@<pi-host>:/etc/ssh/ssh_host_ed25519_key.pub .
ssh-keygen -s $env:USERPROFILE\.ssh\host_ca -I "<pi-host>" -h -n "<pi-host>,<pi-host>.local" -V +52w ssh_host_ed25519_key.pub
scp ssh_host_ed25519_key-cert.pub pi@<pi-host>:/tmp/
```

On the Pi:

```bash
sudo install -m 644 /tmp/ssh_host_ed25519_key-cert.pub /etc/ssh/
echo "HostCertificate /etc/ssh/ssh_host_ed25519_key-cert.pub" | sudo tee /etc/ssh/sshd_config.d/11-host-cert.conf
sudo sshd -t && sudo systemctl restart ssh
```

On your computer, add one line to `$env:USERPROFILE\.ssh\known_hosts`, using the contents of `host_ca.pub`:

```
@cert-authority *.local ssh-ed25519 AAAA...your-host-ca-key... home host CA
```
