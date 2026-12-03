# coding=utf-8
"""Shared token cache protocol used by bp CLI and the SDKs.

- Refreshing the OAuth token is not locked: signin / SSO refresh does not
  revoke the previous refresh_token or STS credentials, so concurrent refreshes
  only cost extra requests.
- Explicit refresh writes back while holding ``<cache>.lock`` (created with
  O_EXCL; only the owner removes it on release). A lock younger than
  ``_LOCK_STALE_AFTER`` seconds (by mtime) makes the writer skip the write;
  an older one is treated as stale, removed and retried once. Two processes
  removing the same stale lock may both write, which is harmless because every
  write is an atomic whole-file replacement with valid credentials.
- After acquiring the lock the cache is reloaded: a missing file (logged out)
  is never recreated, and a change in any baseline field (refreshed by another
  process or re-login) aborts the write. Right before the rename the lock must
  still carry our token and the cache must be byte-identical to the reloaded
  content; otherwise (login / logout ran meanwhile) the write is skipped and
  the temp file removed.
- The write patches the latest JSON on disk, only replacing the refreshed
  top-level fields and keeping every other value as its original JSON text
  (numbers, nesting and formatting are never round-tripped), then replaces the file through a temp file
  in the same directory plus rename. Any failure only skips the write.
- login / logout have the highest priority: they remove ``<cache>.lock`` first
  and then write or delete the cache without waiting.
"""
import binascii
import errno
import hashlib
import json
import os
import socket
import tempfile
import time

from collections import OrderedDict

import six

_LOCK_SUFFIX = ".lock"
# Age after which a lock file is considered stale (a write takes milliseconds).
_LOCK_STALE_AFTER = 10.0
# Bounded retry when Windows reports the target as temporarily in use.
_RENAME_RETRY_WAIT = 1.0
_RETRY_PERIOD = 0.01

_JSON_WHITESPACE = " \t\n\r"


class _TokenCacheSkip(Exception):
    """Base class for conditions where the write is skipped without error."""


class _TokenCacheLockBusy(_TokenCacheSkip):
    """The cache lock is held by another process."""


class _TokenCacheGone(_TokenCacheSkip):
    """The cache file no longer exists (logged out)."""


class _TokenCacheChanged(_TokenCacheSkip):
    """The cache file was updated by another process."""


def _login_cache_filename(login_session):
    return "{}.json".format(hashlib.sha1(login_session.encode("utf-8")).hexdigest())


def _token_cache_filename(start_url, session_name):
    payload = json.dumps({"start_url": start_url, "session_name": session_name},
                         separators=(',', ':'), sort_keys=False)
    digest = hashlib.sha1(payload.encode("utf-8")).hexdigest()
    return "{}.json".format(digest)


def _lock_path(cache_path):
    return cache_path + _LOCK_SUFFIX


def _is_lock_busy_error(e):
    if e.errno == errno.EEXIST:
        return True
    # On Windows a lock file being deleted may briefly report access denied.
    return os.name == "nt" and e.errno == errno.EACCES


def _acquire_lock(cache_path):
    """Create the lock file without waiting and return its token.

    Raises _TokenCacheLockBusy when a fresh lock exists; a stale lock is
    removed and creation is retried once.
    """
    lock_path = _lock_path(cache_path)
    try:
        return _create_lock(lock_path)
    except _TokenCacheLockBusy:
        pass
    try:
        age = time.time() - os.stat(lock_path).st_mtime
        if age <= _LOCK_STALE_AFTER:
            raise _TokenCacheLockBusy()
    except (IOError, OSError):
        pass
    # Stale (or just released): remove and retry once; concurrent removal is harmless.
    _remove_quietly(lock_path)
    return _create_lock(lock_path)


def _create_lock(lock_path):
    token = binascii.hexlify(os.urandom(16)).decode("ascii")
    content = json.dumps({
        "token": token,
        "pid": os.getpid(),
        "host": socket.gethostname(),
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }).encode("utf-8")
    try:
        fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as e:
        if _is_lock_busy_error(e):
            raise _TokenCacheLockBusy()
        raise
    try:
        try:
            _write_all(fd, content)
        finally:
            os.close(fd)
    except (IOError, OSError):
        _remove_quietly(lock_path)
        raise
    return token


def _lock_is_ours(cache_path, token):
    """Return True if the lock file still exists and carries our token
    (login / logout remove it; a stale-lock takeover replaces it)."""
    try:
        with open(_lock_path(cache_path), "rb") as f:
            content = json.loads(f.read().decode("utf-8"))
    except (IOError, OSError, ValueError):
        return False
    return isinstance(content, dict) and content.get("token") == token


def _release_lock(cache_path, token):
    """Remove the lock file only if it still carries our token."""
    if _lock_is_ours(cache_path, token):
        _remove_quietly(_lock_path(cache_path))


def _read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def _check_still_owned(path, token, raw):
    """Raise a _TokenCacheSkip unless the lock still carries our token and the
    cache is byte-identical to raw (re-read under the lock).

    Called right before the rename so a login / logout that ran after the
    re-read (it removes the lock without waiting) is not overwritten or undone.
    """
    if not _lock_is_ours(path, token):
        raise _TokenCacheChanged()
    try:
        now = _read_bytes(path)
    except (IOError, OSError) as e:
        if e.errno == errno.ENOENT:
            raise _TokenCacheGone()
        raise
    if now != raw:
        raise _TokenCacheChanged()


def _skip_json_whitespace(text, idx):
    n = len(text)
    while idx < n and text[idx] in _JSON_WHITESPACE:
        idx += 1
    return idx


def _split_json_object(text):
    """Split a JSON object into an ordered mapping of key -> raw value text.

    Values are kept verbatim: high-precision or out-of-range numbers, large
    integers and nested values are never round-tripped through Python types.
    """
    decoder = json.JSONDecoder()
    n = len(text)
    i = _skip_json_whitespace(text, 0)
    if i >= n or text[i] != "{":
        raise ValueError("token cache is not a JSON object")
    result = OrderedDict()
    i = _skip_json_whitespace(text, i + 1)
    if i < n and text[i] == "}":
        end = i + 1
    else:
        while True:
            if i >= n or text[i] != '"':
                raise ValueError("invalid JSON object key at offset {}".format(i))
            key, i = decoder.raw_decode(text, i)
            i = _skip_json_whitespace(text, i)
            if i >= n or text[i] != ":":
                raise ValueError("expected ':' at offset {}".format(i))
            i = _skip_json_whitespace(text, i + 1)
            _, value_end = decoder.raw_decode(text, i)
            result.pop(key, None)
            result[key] = text[i:value_end]
            i = _skip_json_whitespace(text, value_end)
            if i < n and text[i] == ",":
                i = _skip_json_whitespace(text, i + 1)
                continue
            if i < n and text[i] == "}":
                end = i + 1
                break
            raise ValueError("expected ',' or '}}' at offset {}".format(i))
    if _skip_json_whitespace(text, end) != n:
        raise ValueError("extra data after JSON object")
    return result


def _format_json_object(obj):
    """Format a key -> raw value text mapping as a JSON object."""
    if not obj:
        return u"{}\n"
    lines = [u"  {}: {}".format(json.dumps(k), v) for k, v in obj.items()]
    return u"{\n" + u",\n".join(lines) + u"\n}\n"


def _json_value_equal(a, b):
    """Compare two raw JSON values semantically (ignoring whitespace); None
    means the key is missing."""
    if a is None or b is None:
        return a is None and b is None
    try:
        return _canonical_json(a) == _canonical_json(b)
    except ValueError:
        return a == b


def _canonical_json(raw):
    return json.dumps(json.loads(raw), sort_keys=True, separators=(",", ":"))


def _encode_cache(obj):
    text = json.dumps(obj, indent=2, separators=(',', ': '), ensure_ascii=False)
    if isinstance(text, six.text_type):
        return text.encode("utf-8")
    return text


def _commit_refresh(path, baseline, baseline_keys, patch):
    """Write the refresh result back while holding the cache lock.

    baseline and patch map keys to raw JSON value text (see _split_json_object).

    Raises _TokenCacheChanged when any baseline field differs on disk,
    _TokenCacheGone when the cache no longer exists and _TokenCacheLockBusy
    when another process holds the lock. Other exceptions are real failures.
    """
    token = _acquire_lock(path)
    try:
        try:
            raw = _read_bytes(path)
        except (IOError, OSError) as e:
            if e.errno == errno.ENOENT:
                raise _TokenCacheGone()
            raise
        current = _split_json_object(raw.decode("utf-8"))
        for key in baseline_keys:
            if not _json_value_equal(baseline.get(key), current.get(key)):
                raise _TokenCacheChanged()
        for key, value in patch.items():
            current[key] = value
        _write_file_atomic(path, _format_json_object(current).encode("utf-8"),
                           before_replace=lambda: _check_still_owned(path, token, raw))
    finally:
        _release_lock(path, token)


def _persist_refreshed_token(path, baseline, baseline_keys, patch, provider_name):
    """Return (persisted, error). Lock busy, cache gone or changed are skipped
    silently; other failures are returned and never affect the credentials."""
    try:
        _commit_refresh(path, baseline, baseline_keys, patch)
        return True, None
    except _TokenCacheSkip:
        return False, None
    except Exception as e:
        return False, RuntimeError(
            "{}: refreshed token could not be saved to '{}': {}".format(
                provider_name, path, e
            )
        )


def _write_all(fd, data):
    while data:
        written = os.write(fd, data)
        data = data[written:]


def _write_file_atomic(path, data, before_replace=None):
    """Replace path through a temp file in the same directory (mode 0600).

    The target is never removed first, so readers never see a missing cache.
    before_replace runs right before the rename; if it raises, the temp file
    is removed and the target is left untouched.
    """
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp_path = tempfile.mkstemp(
        dir=directory, prefix="." + os.path.basename(path) + ".tmp-"
    )
    closed = False
    try:
        if os.name != "nt":
            os.chmod(tmp_path, 0o600)
        _write_all(fd, data)
        os.fsync(fd)
        os.close(fd)
        closed = True
        if before_replace is not None:
            before_replace()
        _rename_replace(tmp_path, path)
    except BaseException:
        if not closed:
            try:
                os.close(fd)
            except OSError:
                pass
        _remove_quietly(tmp_path)
        raise
    # The rename took effect; a failed directory sync only affects durability.
    _sync_dir(directory)


def _rename_replace(src, dst):
    deadline = time.time() + _RENAME_RETRY_WAIT
    while True:
        try:
            _replace(src, dst)
            return
        except OSError:
            if os.name != "nt" or time.time() >= deadline:
                raise
        time.sleep(_RETRY_PERIOD)


def _replace(src, dst):
    if hasattr(os, "replace"):
        os.replace(src, dst)
    elif os.name != "nt":
        os.rename(src, dst)
    else:  # pragma: no cover - Python 2 on Windows
        import ctypes
        movefile_replace_existing = 0x1
        movefile_write_through = 0x8
        if not ctypes.windll.kernel32.MoveFileExW(
                six.text_type(src), six.text_type(dst),
                movefile_replace_existing | movefile_write_through):
            raise ctypes.WinError()


def _sync_dir(directory):
    if os.name == "nt":
        return
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass


def login_token_cache_path(cache_dir, login_session):
    """Return the console-login cache path for login_session, following the bp
    CLI naming rule: <cache_dir>/sha1(login_session).json."""
    return os.path.join(cache_dir, _login_cache_filename(login_session))


def sso_token_cache_path(cache_dir, start_url, session_name):
    """Return the SSO token cache path for (start_url, session_name), following
    the bp CLI naming rule."""
    return os.path.join(cache_dir, _token_cache_filename(start_url, session_name))


def save_token_cache_file(path, data):
    """Write a token cache (for login flows).

    login has the highest priority: the cache lock is removed first and the
    file is replaced atomically without waiting for other processes. data is a
    dict or a JSON object string/bytes; the directory is created with 0700.
    """
    if isinstance(data, dict):
        payload = _encode_cache(data)
    else:
        payload = data.encode("utf-8") if isinstance(data, six.text_type) else data
        try:
            obj = json.loads(payload.decode("utf-8"))
        except ValueError:
            obj = None
        if not isinstance(obj, dict):
            raise ValueError("token cache data for {} is not a JSON object".format(path))
    directory = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(directory):
        try:
            os.makedirs(directory, 0o700)
        except OSError as e:
            if e.errno != errno.EEXIST:
                raise
    _remove_quietly(_lock_path(path))
    _write_file_atomic(path, payload)


def remove_token_cache_file(path):
    """Delete a token cache (for logout).

    logout has the highest priority: the cache lock is removed first, then the
    cache file. A missing file is treated as success.
    """
    _remove_quietly(_lock_path(path))
    try:
        os.remove(path)
    except OSError as e:
        if e.errno != errno.ENOENT:
            raise
