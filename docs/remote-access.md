# Using ARE from anywhere: Cloudflare Tunnel

ARE runs on your PC. A Cloudflare Tunnel lets you open it from anywhere without opening a port on your router:
`cloudflared` on your PC connects out to Cloudflare, and Cloudflare sends visitors through that connection.

**ARE has no login of its own.** Through its API, anyone who reaches it could read files on your PC by their path,
delete data, install plugins and packs, and use your agy and Claude accounts. So every request that comes through a
tunnel must pass a password gate (in `apps/desktop/vite.config.ts` for the dev server, and in
`services/orchestrator/webapp.py` for the backend, which serves the built app):

- Cloudflare marks every request it forwards (`cf-connecting-ip`, `cf-ray`); requests made on your PC never carry
  those headers, so local use needs no password;
- tunnel requests need HTTP Basic credentials (user `are`) matching `data/tunnel/password.json`, a salted SHA-256
  that `tunnel.ps1` writes; the gate covers the pages, the `/api` calls and the live-reload connection;
- with no password file, tunnel requests are refused (the gate fails closed); `tunnel.ps1` removes the file when it
  stops.

`tunnel.ps1` only reports the address after checking that an anonymous request is turned away and the password is
accepted.

## Quick tunnel: a random address, no account

```
./run.ps1          # start ARE (restart it after updating, so the gate is loaded)
./tunnel.ps1       # prints the address, the user name and a fresh random password
```

The address looks like `https://twelve-hunting-bath-launch.trycloudflare.com` and changes every time the tunnel
starts. Open it, enter user `are` and the password; the browser remembers them for that address. Ctrl+C stops the
tunnel; ARE keeps running locally.

To keep the same password every time, save it once:

```
./tunnel.ps1 -SavePassword     # asks twice, hidden; stored encrypted (Windows DPAPI) for your account only
./tunnel.ps1                   # now uses the saved password ("Password: your saved password")
./tunnel.ps1 -ForgetPassword   # back to a new random password on every start
```

`-Password "..."` sets a password for one run only. If you close the tunnel's window instead of pressing Ctrl+C,
the tunnel keeps running in the background: `./tunnel.ps1 -Stop` turns it off (the next start also does this).

Quick tunnels are meant for testing and demos: Cloudflare gives no uptime guarantee for them.

## Faster remote use: the built app

By default the tunnel reaches Vite's development server, which sends hundreds of small source files to every visitor.
`-Built` builds the app once and tunnels to the backend instead, which serves the build at `http://localhost:8000`
next to the API (same password gate):

```
./run.ps1                 # ARE as usual (the backend must be running)
./tunnel.ps1 -Built       # npm run build, then the tunnel to :8000
./tunnel.ps1 -Built -NoBuild   # reuse the last build (rebuild after updating ARE)
```

`-Built` works with `-Hostname` and the password options too. On this PC, `http://localhost:8000` shows the last
build; `http://localhost:1420` is still the development server with the latest code.

## Your own domain: a fixed address with Cloudflare Access

For a fixed address such as `https://are.zyrus-sky.qzz.io`, add a domain to a free Cloudflare account and put
Cloudflare Access (email login) in front of it as well.

1. Get a domain that can use Cloudflare's nameservers:
   - DigitalPlat FreeDomain (dash.domain.digitalplat.org): free `name.qzz.io`, `name.dpdns.org`, `name.us.kg`;
     one domain per account;
   - GitHub Student Developer Pack (education.github.com/pack): a `.me`, `.tech`, `.dev` or `.app` domain free
     for a year;
   - not is-a.dev: it does not allow delegating a name to Cloudflare.
2. In dash.cloudflare.com choose **Add a domain** (Free plan), then set the two nameservers Cloudflare shows at your
   registrar. Wait until the domain is **Active**.
3. In **Zero Trust → Access → Applications**, add a **Self-hosted** application for the address (for example
   `are.zyrus-sky.qzz.io`) with a policy that allows only your email.
4. Run:

```
cloudflared tunnel login                         # once; pick your domain in the browser
./tunnel.ps1 -Hostname are.zyrus-sky.qzz.io      # creates the tunnel once, routes the address, runs it
```

The script checks that an anonymous request is redirected to your `cloudflareaccess.com` login, and stops if not.
Visitors then pass the Access login and ARE's password.

## Good to know

- The tunnel works only while `tunnel.ps1` runs, your PC is on and ARE is running.
- Everyone you let in has full use of ARE, including your data and agent accounts. Share the address and password
  only with people you trust.
- Without `-Built`, visitors get Vite's development server, which is slow over the internet; use `-Built` for
  anything longer than a quick look.
- If a tunnel ended without cleaning up, `data/tunnel/password.json` stays behind. It opens nothing by itself (no
  tunnel, no remote access), and `./tunnel.ps1 -Stop` removes it.
