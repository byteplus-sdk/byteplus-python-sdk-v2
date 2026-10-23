[← Overview](0-Overview.md) | Credentials[(中文)](1-Credentials-zh.md) | [Endpoint →](2-Endpoint.md)

---

## Credentials

The BytePlus Python SDK supports explicit credentials and `CredentialProvider`-based automatic resolution.

### Credential Providers Overview

| Provider | Purpose | Refresh Support | Typical Scenario |
| --- | --- | --- | --- |
| `StaticCredentialProvider` | Static AK/SK(/Token) | No | Long-lived server-side credentials |
| `StsCredentialProvider` | STS AssumeRole | Yes | Role-based temporary credentials |
| `StsOidcCredentialProvider` | STS AssumeRoleWithOIDC | Yes | OIDC federation |
| `StsSamlCredentialProvider` | STS AssumeRoleWithSAML | Yes | SAML federation |
| `EnvironmentVariableCredentialProvider` | Read from env vars | No | CI/CD and container env injection |
| `CLIConfigCredentialProvider` | Read from `~/.byteplus/config.json` | Depends on mode | Reuse CLI login/profile |
| `CLIOrDefaultCredentialProvider` | CLI profile if selected, else default chain | Depends on delegated provider | Behave like the CLI |
| `EcsRoleCredentialProvider` | Read from ECS IMDS | Yes | ECS instance role credentials |
| `DefaultCredentialProvider` | Chain wrapper | Depends on delegated provider | No AK/SK in application code |

### AK/SK

AK/SK is a pair of permanent access keys created in the BytePlus console. The SDK signs each request to authenticate.

> ⚠️ **Notes**
>
> 1. Do not embed or expose AK/SK in client-side applications.
> 2. Use a configuration center or environment variables.
> 3. Follow least privilege principles.

The SDK supports both global `configuration` and per-request runtime options (`RuntimeOption`). Runtime options override global configuration.

```python
import byteplussdkcore, byteplussdkecs
from byteplussdkcore.rest import ApiException
from byteplussdkcore.interceptor import RuntimeOption

# Global configuration
configuration = byteplussdkcore.Configuration()
configuration.ak = "Your ak"
configuration.sk = "Your sk"
configuration.debug = True
byteplussdkcore.Configuration.set_default(configuration)

# Per-request runtime options (override global configuration)
runtime_options = RuntimeOption(
  ak="Your ak",
  sk="Your sk",
  client_side_validation=True,
)

api_instance = byteplussdkecs.ECSApi()
create_command_request = byteplussdkecs.CreateCommandRequest(
    command_content="ls -l",
    description="Your command description",
    name="Your command name",
    type="command",
    _configuration=runtime_options,
)

try:
    api_instance.create_command(create_command_request)
except ApiException:
    pass
```

### STS Token

STS (Security Token Service) provides temporary credentials (temporary AK/SK and Token).

> ⚠️ **Notes**
>
> 1. Least privilege.
> 2. Use a reasonable TTL. Shorter is safer; avoid exceeding 1 hour.

```python
import byteplussdkcore, byteplussdkecs
from byteplussdkcore.rest import ApiException
from byteplussdkcore.interceptor import RuntimeOption

# Global configuration
configuration = byteplussdkcore.Configuration()
configuration.ak = "Your ak"
configuration.sk = "Your sk"
configuration.session_token = "Your session token"
configuration.debug = True
byteplussdkcore.Configuration.set_default(configuration)

# Per-request runtime options
runtime_options = RuntimeOption(
  ak="Your ak",
  sk="Your sk",
  session_token="Your session token",
  client_side_validation=True,
)

api_instance = byteplussdkecs.ECSApi()
create_command_request = byteplussdkecs.CreateCommandRequest(
    command_content="ls -l",
    description="Your command description",
    name="Your command name",
    type="command",
    _configuration=runtime_options,
)

try:
    api_instance.create_command(create_command_request)
except ApiException:
    pass
```

### STS AssumeRole

STS AssumeRole obtains temporary credentials by assuming an IAM role. Use the role credentials to perform actual API calls.

```python
from __future__ import print_function
import byteplussdkcore
import byteplussdkvpc
from byteplussdkcore.rest import ApiException
from byteplussdkcore.auth.providers.sts_provider import StsCredentialProvider

if __name__ == '__main__':
    # Do NOT leak credentials in example code.
    configuration = byteplussdkcore.Configuration()
    configuration.region = "ap-singapore-1"

    configuration.credential_provider = StsCredentialProvider(
        ak="Your ak",
        sk="Your sk",
        role_name="Your role name",
        account_id="Your account id",
        duration_seconds=3600,
        scheme="https",
        host="open.byteplusapi.com",
        region="ap-singapore-1",
        timeout=30,
        expired_buffer_seconds=60,
        policy='{"Statement":[{"Effect":"Allow","Action":["vpc:CreateVpc"],"Resource":["*"],"Condition":{"StringEquals":{"byteplus:RequestedRegion":["ap-singapore-1"]}}}]}',
        proxy_url="http://user:pass@10.0.0.1:8080",  # empty: client fallback, then STS defaults/environment
        ca_file="/path/to/ca.pem",                   # empty: inherited ssl_ca_cert, otherwise certifi
        insecure_skip_verify=False,                  # explicit CA enables verification; True skips it (debugging only)
    )

    byteplussdkcore.Configuration.set_default(configuration)
    api_instance = byteplussdkvpc.VPCApi()
    create_vpc_request = byteplussdkvpc.CreateVpcRequest(
        cidr_block="192.168.0.0/16",
        dns_servers=["10.0.0.1", "10.1.1.2"],
    )

    try:
        api_instance.create_vpc(create_vpc_request)
    except ApiException:
        pass
```

> The proxy/TLS parameters (`proxy_url` / `ca_file` / `insecure_skip_verify`) are documented in full under [Proxy & TLS](4-Proxy.md).

### STS AssumeRoleWithOidc

STS AssumeRoleWithOidc obtains temporary credentials via an OIDC token.

The SDK has a single OIDC implementation: `StsOidcCredentialProvider`.

- Backward-compatible mode: `role_name + account_id + oidc_token` (all optional; missing values do NOT read env vars)
- Env-aware mode: `role_trn + oidc_token_file` (all optional; missing values fall back to env vars)
- All parameters are optional. When none are provided, the provider reads entirely from environment variables.

Supported OIDC env vars:

- `BYTEPLUS_OIDC_ROLE_TRN`
- `BYTEPLUS_OIDC_TOKEN_FILE`
- `BYTEPLUS_OIDC_ROLE_SESSION_NAME`
- `BYTEPLUS_OIDC_ROLE_POLICY`
- `BYTEPLUS_OIDC_STS_ENDPOINT`

Backward-compatible example:

```python
from __future__ import print_function
import byteplussdkcore
import byteplussdkvpc
from byteplussdkcore.rest import ApiException
from byteplussdkcore.auth.providers.sts_oidc_provider import StsOidcCredentialProvider

if __name__ == '__main__':
    configuration = byteplussdkcore.Configuration()
    configuration.region = "ap-southeast-1"

    configuration.credential_provider = StsOidcCredentialProvider(
        role_name="Your role name",
        account_id="Your account id",
        # Alternatively, pass the full role_trn directly (overrides role_name + account_id):
        # role_trn="trn:iam::2110400000:role/role123",
        oidc_token="your oidc token",
        duration_seconds=3600,
        scheme="https",
        host="sts.byteplusapi.com",
        region="ap-southeast-1",
        timeout=30,
        expired_buffer_seconds=60,
        policy='{"Statement":[{"Effect":"Allow","Action":["vpc:CreateVpc"],"Resource":["*"],"Condition":{"StringEquals":{"byteplus:RequestedRegion":["ap-southeast-1"]}}}]}',
        max_retries=3,     # optional, total HTTP attempts (including the first; min 1), defaults to 3 (initial request plus up to two retries)
        retry_interval=1,  # optional, seconds between retries, defaults to 1
        proxy_url="http://user:pass@10.0.0.1:8080",  # empty: client fallback, then STS defaults/environment
        ca_file="/path/to/ca.pem",                   # empty: inherited ssl_ca_cert, otherwise certifi
        insecure_skip_verify=False,                  # explicit CA enables verification; True skips it (debugging only)
    )

    byteplussdkcore.Configuration.set_default(configuration)
    api_instance = byteplussdkvpc.VPCApi()
    create_vpc_request = byteplussdkvpc.CreateVpcRequest(
        cidr_block="192.168.0.0/16",
        dns_servers=["10.0.0.1", "10.1.1.2"],
    )

    try:
        api_instance.create_vpc(create_vpc_request)
    except ApiException:
        pass
```

> The proxy/TLS parameters (`proxy_url` / `ca_file` / `insecure_skip_verify`) are documented in full under [Proxy & TLS](4-Proxy.md).

Env-aware example:

```python
import os
import byteplussdkcore
from byteplussdkcore.auth.providers.sts_oidc_provider import StsOidcCredentialProvider

os.environ["BYTEPLUS_OIDC_ROLE_TRN"] = "trn:iam::1234567890:role/oidc-role"
os.environ["BYTEPLUS_OIDC_TOKEN_FILE"] = "/var/run/secrets/oidc/token"

configuration = byteplussdkcore.Configuration()
configuration.region = "ap-southeast-1"
configuration.credential_provider = StsOidcCredentialProvider()
byteplussdkcore.Configuration.set_default(configuration)
```

### STS AssumeRoleWithSaml

STS AssumeRoleWithSaml obtains temporary credentials via a SAML assertion.

Role TRN resolution (same style as OIDC):

- `role_trn` (explicit) takes priority.
- Otherwise `role_name + account_id` is assembled into `trn:iam::{account_id}:role/{role_name}`.

SAML Provider TRN resolution:

- `saml_provider_trn` (explicit) takes priority.
- Otherwise `account_id + provider_name` is assembled into `trn:iam::{account_id}:saml-provider/{provider_name}`.
- When only `role_trn + provider_name` are passed, `account_id` is parsed out of `role_trn` and combined with `provider_name`.

```python
from __future__ import print_function
import byteplussdkcore
import byteplussdkvpc
from byteplussdkcore.rest import ApiException
from byteplussdkcore.auth.providers.sts_saml_provider import StsSamlCredentialProvider

if __name__ == '__main__':
    configuration = byteplussdkcore.Configuration()
    configuration.region = "ap-southeast-1"

    configuration.credential_provider = StsSamlCredentialProvider(
        role_name="Your role name",
        account_id="Your account id",
        # Alternatively, pass the full role_trn directly (overrides role_name + account_id):
        # role_trn="trn:iam::2110400000:role/role123",
        provider_name="your provider name",
        # Alternatively, pass the full saml_provider_trn directly (overrides account_id + provider_name):
        # saml_provider_trn="trn:iam::2110400000:saml-provider/provider123",
        saml_resp="your saml resp",
        duration_seconds=3600,
        scheme="https",
        host="sts.byteplusapi.com",
        region="ap-southeast-1",
        timeout=30,
        expired_buffer_seconds=60,
        policy='{"Statement":[{"Effect":"Allow","Action":["vpc:CreateVpc"],"Resource":["*"],"Condition":{"StringEquals":{"byteplus:RequestedRegion":["ap-southeast-1"]}}}]}',
        max_retries=3,     # optional, total HTTP attempts (including the first; min 1), defaults to 3 (initial request plus up to two retries)
        retry_interval=1,  # optional, seconds between retries, defaults to 1
        proxy_url="http://user:pass@10.0.0.1:8080",  # empty: client fallback, then STS defaults/environment
        ca_file="/path/to/ca.pem",                   # empty: inherited ssl_ca_cert, otherwise certifi
        insecure_skip_verify=False,                  # explicit CA enables verification; True skips it (debugging only)
    )

    byteplussdkcore.Configuration.set_default(configuration)
    api_instance = byteplussdkvpc.VPCApi()
    create_vpc_request = byteplussdkvpc.CreateVpcRequest(
        cidr_block="192.168.0.0/16",
        dns_servers=["10.0.0.1", "10.1.1.2"],
    )

    try:
        api_instance.create_vpc(create_vpc_request)
    except ApiException:
        pass
```

> The proxy/TLS parameters (`proxy_url` / `ca_file` / `insecure_skip_verify`) are documented in full under [Proxy & TLS](4-Proxy.md).

### Environment Variable Credential Provider

`EnvironmentVariableCredentialProvider` reads credentials from:

- `BYTEPLUS_ACCESSKEY` / `BYTEPLUS_ACCESS_KEY`
- `BYTEPLUS_SECRETKEY` / `BYTEPLUS_SECRET_KEY`
- `BYTEPLUS_SESSION_TOKEN` (optional)

```python
import os
import byteplussdkcore
from byteplussdkcore.auth.providers.env_provider import EnvironmentVariableCredentialProvider

os.environ["BYTEPLUS_ACCESSKEY"] = "YourAK"
os.environ["BYTEPLUS_SECRETKEY"] = "YourSK"

configuration = byteplussdkcore.Configuration()
configuration.region = "ap-southeast-1"
configuration.credential_provider = EnvironmentVariableCredentialProvider()
byteplussdkcore.Configuration.set_default(configuration)
```

### CLI Config Credential Provider

`CLIConfigCredentialProvider` reads `~/.byteplus/config.json` by default.

- Config path priority: constructor `config_path` > `BYTEPLUS_CLI_CONFIG_FILE` > `~/.byteplus/config.json`
- Profile priority: constructor `profile_name` > `BYTEPLUS_PROFILE` > `current` in config > `default`

Supported modes in profile (case-insensitive):

- `AK` / empty
- `StsToken`
- `RamRoleArn` (delegates to `StsCredentialProvider`)
- `OIDC` (delegates to `StsOidcCredentialProvider`)
- `EcsRole` (delegates to `EcsRoleCredentialProvider`)
- `SSO` Reads the OAuth token from the CLI sso cache and obtains role STS credentials (by default the SDK refreshes the access token in memory only; see [Runtime Refresh Behavior](#runtime-refresh-behavior-sso--console-login))
- `console-login` Reads STS credentials from the CLI console-login cache (by default the SDK refreshes via OAuth `refresh_token` in memory only; see [Runtime Refresh Behavior](#runtime-refresh-behavior-sso--console-login))
  - Required: `login-session`
  - Run `bp login` first so the CLI writes `mode: "console-login"` and `login-session` into the selected profile.
  - Reads the cache written by the `bp login` CLI command at `<cli-config-dir>/login/cache/<sha1(login_session)>.json` (or `BYTEPLUS_LOGIN_CACHE_DIRECTORY`). Refresh is performed automatically via the OAuth `refresh_token` grant when the cached STS credentials are near expiry.

Example: explicitly use CLI provider with a specified profile and config path.

```python
import os

import byteplussdkcore
from byteplussdkcore.auth.providers.cli_config_provider import CLIConfigCredentialProvider

configuration = byteplussdkcore.Configuration()
configuration.region = "ap-southeast-1"
configuration.credential_provider = CLIConfigCredentialProvider(
    profile_name="prod",
    config_path=os.path.expanduser("~/.byteplus/config.json"),
)
byteplussdkcore.Configuration.set_default(configuration)
```

#### Runtime Refresh Behavior (sso / console-login)

For `sso` and `console-login` modes the SDK offers two ways to refresh:

- **Default (`CLIConfigCredentialProvider` / default credential chain): refresh
  in memory only.** On every renewal the SDK re-reads
  `~/.byteplus/login/cache/*.json` (console-login) or
  `~/.byteplus/sso/cache/*.json` (SSO). If the cached `access_token` is not
  within its expiry buffer (60 seconds) it is used directly; otherwise the
  cached `refresh_token` is exchanged at the OAuth `/token` endpoint and the
  result is kept in memory only. No file is written. SSO then calls
  CloudIdentity Portal `GetRoleCredentials`; console-login parses STS from the
  refreshed signin access token.
- **Explicit refresh (`refresh_cli_credentials`): refresh and write back.**
  Intended for bp and other command-line tools built on the CLI credentials:
  call it at the start of each command. When the `access_token` has expired it
  is refreshed and written back to the cache, so later processes (including
  the default mode) reuse it instead of refreshing again. It returns a
  `CLIRefreshResult` with `credentials`, `refreshed`, `persisted` and
  `persist_error`.

Explicit refresh follows the shared cache protocol used by bp and the SDKs of
all languages (see
[`token_cache_store.py`](../byteplussdkcore/auth/providers/token_cache_store.py) and
[`cli_config_provider.py`](../byteplussdkcore/auth/providers/cli_config_provider.py)):

- The OAuth refresh itself is not locked. Writing back holds `<cache file>.lock`
  (created atomically with O_EXCL). If the lock exists the write is skipped; a
  lock older than 10 seconds (by modification time) is treated as stale,
  removed and retried once. The cache is re-read after acquiring the lock.
- If the cache has been deleted (`bp logout` / `bp sso logout`) it is not
  recreated; if another process has already updated it, the write is
  abandoned. In both cases `persisted` is `False` and `persist_error` is `None`.
- The write uses the latest content on disk as its base, only overrides the
  refreshed top-level fields, keeps every other field as its original JSON
  text (high-precision numbers, large integers and nested values are not
  converted), and atomically replaces the file
  through a temp file plus rename (`os.replace`).
- Right before the rename, the write-back re-checks that the lock is still
  owned by this process and that the cache is byte-identical to the copy
  re-read under the lock; otherwise it skips the write-back (credentials are
  still returned). This narrows, but cannot fully close, the window against a
  concurrent login / logout: in rare timing, a cache may reappear once after
  logout, or one new login may be overwritten; simply run `bp logout` /
  `bp login` again.
- When the write fails (directory not writable, disk full, ...)
  `persist_error` gives the reason; the returned credentials are still valid,
  the cache file is left untouched and the next process refreshes again.
  Writes by another process in progress are skipped silently.
- `bp login` / `bp logout` have the highest priority: they remove the lock file
  first and then write or delete the cache (`save_token_cache_file` /
  `remove_token_cache_file`, together with `login_token_cache_path` /
  `sso_token_cache_path`, importable from
  `byteplussdkcore.auth.providers.cli_config_provider`).
- For a credential object reused for a long time (e.g. a long-running
  process), use `PersistentCLIConfigCredentialProvider`; later renewals are
  written back as well, and `last_persist_error()` returns the latest write
  failure.
- The SDK never writes `config.json`; SSO role STS credentials are kept in
  memory only.

Common behaviour of both modes:

- **Logout**: after the cache has been deleted the SDK never renews with the
  in-memory `refresh_token`; STS credentials already obtained remain usable
  until they expire.
- **Refresh-token expiry**: when the server rejects the `refresh_token`
  (e.g. `invalid_grant`) or refresh can no longer proceed, the SDK raises a
  clear error instructing the user to run `bp login` (console-login) or
  `bp sso login` (SSO).
- **Concurrency**: a per-process lock serializes refreshes.

```python
from byteplussdkcore.auth.providers.cli_config_provider import refresh_cli_credentials

result = refresh_cli_credentials()  # profile: profile_name > BYTEPLUS_PROFILE > config "current" > "default"; config_path is optional
if result.persist_error is not None:
    pass  # credentials are usable, the token cache was not updated
print(result.credentials.ak)
```

### CLI-or-Default Credential Provider

`CLIOrDefaultCredentialProvider` picks credentials the same way the `bp` CLI
does for a command: use a CLI profile when one is selected, otherwise fall back
to the default credential chain. The selection happens once, in the
constructor.

1. Constructor `profile_name` (whitespace stripped, non-empty): the profile must
   exist in the config file, otherwise `RuntimeError` (`profile '<name>' not
   found in config file.`).
2. Otherwise the `current` field of the config file, then `BYTEPLUS_PROFILE`, then
   `BYTEPLUS_CLI_PROFILE`. If that profile exists it is used; if it does not exist the
   default chain is used (no error).
3. A selected profile is resolved by `CLIConfigCredentialProvider` with the
   profile name passed explicitly, so `BYTEPLUS_ACCESS_KEY` / `BYTEPLUS_SECRET_KEY` in the environment do not
   override it.
4. Without a selected profile: if `BYTEPLUS_DISABLE_DEFAULT_CREDENTIALS=true` a `RuntimeError` is raised;
   otherwise `DefaultCredentialProvider` is used.

- Config path priority: constructor `config_path` > `BYTEPLUS_CLI_CONFIG_FILE` > `~/.byteplus/config.json`
- A missing, unreadable or malformed config file is treated as "no config":
  the default chain is used, and an explicit `profile_name` raises because the
  profile cannot be found. (The CLI ignores `--profile` in that case; the SDK
  raises instead of silently using other credentials.)
- Read-only attributes: `profile_name` (`None` when the default chain is used),
  `source` (`explicit`, `current`, `env:BYTEPLUS_PROFILE`, `env:BYTEPLUS_CLI_PROFILE` or
  `default-chain`) and `uses_default_chain`.
- sso / console-login tokens are refreshed in memory only; this provider
  writes no file. Use `refresh_cli_credentials` to write refreshed tokens back.

```python
import byteplussdkcore
from byteplussdkcore.auth.providers import CLIOrDefaultCredentialProvider

provider = CLIOrDefaultCredentialProvider()  # or profile_name="prod", config_path=...
print(provider.profile_name, provider.source, provider.uses_default_chain)

configuration = byteplussdkcore.Configuration()
configuration.region = "ap-southeast-1"
configuration.credential_provider = provider
byteplussdkcore.Configuration.set_default(configuration)
```

### ECS Role Credential Provider

`EcsRoleCredentialProvider` reads temporary credentials from ECS IMDS.

- `role_name` priority: constructor arg > `BYTEPLUS_ECS_METADATA` > auto-detect from IMDS
- disable switch: `BYTEPLUS_ECS_METADATA_DISABLED=true`

```python
import byteplussdkcore
from byteplussdkcore.auth.providers.ecs_role_provider import EcsRoleCredentialProvider

configuration = byteplussdkcore.Configuration()
configuration.region = "ap-southeast-1"
# Omit role_name to read BYTEPLUS_ECS_METADATA or auto-detect the role name from IMDS.
configuration.credential_provider = EcsRoleCredentialProvider(role_name="your-ecs-role-name")
byteplussdkcore.Configuration.set_default(configuration)
```

### Default Credential Provider

When `ak`, `sk`, and `credential_provider` are all unset, the SDK automatically uses `DefaultCredentialProvider` — no manual configuration is needed.

You can also explicitly set it if you need to customize options (e.g., `role_name`).

Default chain order:

1. `EnvironmentVariableCredentialProvider`
2. `StsOidcCredentialProvider`
3. `CLIConfigCredentialProvider`
4. `EcsRoleCredentialProvider`

By default, `reuse_last_provider_enabled=True`, so the last successful provider is reused first on later calls.

```python
import byteplussdkcore
from byteplussdkcore.auth.providers.default_provider import DefaultCredentialProvider

configuration = byteplussdkcore.Configuration()
configuration.region = "ap-southeast-1"
configuration.credential_provider = DefaultCredentialProvider()
byteplussdkcore.Configuration.set_default(configuration)
```

---

[← Overview](0-Overview.md) | Credentials[(中文)](1-Credentials-zh.md) | [Endpoint →](2-Endpoint.md)
