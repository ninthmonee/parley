"""Account maintenance helpers used by the command line entry point."""
import getpass
import secrets

from parley.core.security import hash_password
from parley.db.connection import accounts


def reset_password(username, password=None, stream=None):
    username = (username or '').strip()
    if password is None:
        try:
            password = getpass.getpass(f'{username} 的新密码（至少 6 位）：')
        except (EOFError, KeyboardInterrupt):
            raise SystemExit('已取消。')
    if len(password or '') < 6:
        raise SystemExit('密码至少 6 位')
    salt = secrets.token_hex(16)
    with accounts() as db:
        cur = db.execute(
            'UPDATE users SET pw_hash=?, salt=? WHERE username=?',
            (hash_password(password, salt), salt, username),
        )
        if not cur.rowcount:
            raise SystemExit('没有这个用户名')
        db.execute(
            'DELETE FROM sessions WHERE user_id=(SELECT id FROM users WHERE username=?)',
            (username,),
        )
    if stream is not None:
        stream.write('密码已更新，所有设备需要重新登录。\n')
    else:
        print('密码已更新，所有设备需要重新登录。')
    return True
