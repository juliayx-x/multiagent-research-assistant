# gateway

Go API gateway (stdlib `net/http`). The only public entry point: it logs users in, rate limits them and proxies `/api/*` to the agent. The agent (`agent/`, :8000) is **internal**: it listens on 127.0.0.1 and trusts the `X-User-Email` header, so only the gateway should be able to reach it.

```bash
make gateway        # go run ./cmd/gateway on :8080 (needs postgres + redis, and the agent for /api and /readyz)
make gateway-test   # go vet + go test, no postgres/redis/agent needed
```

Layout: `cmd/gateway` (main, graceful shutdown), `internal/config`, `auth` (jwt, bcrypt, handlers), `ratelimit` (redis), `proxy` (reverse proxy), `server` (routes, middleware, health), `store` (pgx users), `httpx` (helpers).

## routes

| route | auth | what |
|---|---|---|
| `GET /healthz` | no | the gateway process is up (touches nothing else) |
| `GET /readyz` | no | checks agent `/health`, postgres and redis; `503` if any is down |
| `POST /auth/register` | no | `{email, password}` (password 8 to 72 bytes). `201` + session cookie, `409` if the email is taken |
| `POST /auth/login` | no | `{email, password}`. `200` + session cookie; `401 wrong email or password` for any failure |
| `POST /auth/logout` | no | clears the cookie, `204` |
| `GET /auth/me` | yes | `{id, email}` or `401` |
| `/api/*` | yes | strips `/api` and forwards to the agent (`/api/documents` -> `/documents`, `/api/query` -> `/query`) |

Errors are `{"detail": "..."}`, the same shape the agent uses.

## auth flow

Passwords are hashed with bcrypt. A successful register or login sets an HS256 JWT (`sub` = user id, `email`, 24 h expiry) in the `rag_session` cookie: `HttpOnly` (scripts can't read it), `SameSite=Lax`, `Secure` only when `COOKIE_SECURE=true` (off for http://localhost). `Authorization: Bearer <token>` is accepted too, for curl and tests. Login always runs a bcrypt comparison, even for unknown emails, so failures look and cost the same.

For every `/api/*` request the gateway **deletes any client-sent `X-User-Email`, `Cookie` and `Authorization` header and sets `X-User-Email` from the verified token** before forwarding, so a client cannot act as someone else. It also forwards `X-Request-Id` (generated if the client sent none, echoed on the response).

Users the Python side created in phase 1 to 3 (for example `dev@local`) have the placeholder hash `no-login-in-phase-1`. Nobody can log in with that. With `GATEWAY_ENV=dev` (the default), registering that email **claims the row** (it gets a real hash and keeps its documents). With any other `GATEWAY_ENV` the claim is refused (409), so nobody can take over such an account in a shared deployment.

Logout only clears the cookie. Tokens are stateless, so a copied token stays valid until it expires (24 h).

## rate limits

Counted in redis (fixed one-minute windows, one small Lua script: `INCR` + `PEXPIRE` together), so several gateway instances share the counts. Over the limit gives `429` with `Retry-After`.

| what | key | default |
|---|---|---|
| `POST /api/query` | user | 20 / min |
| `POST /api/documents` | user | 10 / min |
| `POST /auth/login` | client ip | 10 / min |
| `POST /auth/register` | client ip | 10 / min |

If redis is unreachable the limiter **fails open**: the request goes through and a warning is logged. Availability beats strict limiting for a personal-scale app; a stricter service might fail closed on login only. Fixed windows allow a burst of up to 2x the limit across a window boundary, which is fine here.

## streaming (sse)

`httputil.ReverseProxy` with `FlushInterval: -1` flushes after every write, so each `sources` / `token` / `done` event reaches the browser as the agent sends it. The proxy asks the agent for `identity` encoding (no gzip, which would buffer) and leaves `Content-Type: text/event-stream` alone. The outgoing request uses the client's request context, so closing the browser tab or pressing Stop cancels the call to the agent. The server has no `WriteTimeout` (it would cut long answers) and the proxy only limits the wait for the first response byte (2 min).

Request bodies are limited to `MAX_UPLOAD_MB` (`413` before the agent is contacted when `Content-Length` is known, otherwise cut off while streaming).

## environment

All optional in dev. Defaults in `internal/config`.

| var | default | meaning |
|---|---|---|
| `PORT` | `8080` | listen port |
| `AGENT_URL` | `http://localhost:8000` | internal agent |
| `DATABASE_URL` | local postgres (same default as the python side) | users table |
| `REDIS_URL` | `redis://localhost:6379/0` | rate limits |
| `JWT_SECRET` | random per start in dev | at least 32 characters; **required** unless `GATEWAY_ENV=dev` |
| `GATEWAY_ENV` | `dev` | anything else requires `JWT_SECRET` |
| `COOKIE_SECURE` | `false` | set `true` behind https |
| `COOKIE_NAME` | `rag_session` | |
| `MAX_UPLOAD_MB` | `25` | request body limit |
| `RATE_QUERY_PER_MIN`, `RATE_UPLOAD_PER_MIN`, `RATE_LOGIN_PER_MIN`, `RATE_REGISTER_PER_MIN` | 20, 10, 10, 10 | `0` turns a rule off |
| `TRUST_PROXY` | `false` | take the client ip from `X-Forwarded-For` (only behind a proxy you control) |

In dev the random `JWT_SECRET` means everyone is logged out when the gateway restarts; set one in `.env` to keep sessions. There is no CORS: the browser reaches the gateway through the vite dev proxy (same origin).

Logs are JSON lines (`method`, `path`, `status`, `duration_ms`, `user_id`, `request_id`); bodies, passwords, tokens and query strings are never logged.
