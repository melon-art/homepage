"""Create or list website accounts."""
import argparse
import getpass
from pathlib import Path

try:
    from .auth import AuthStore
except ImportError:
    from auth import AuthStore


parser = argparse.ArgumentParser()
parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
sub = parser.add_subparsers(dest='action', required=True)
create = sub.add_parser('create')
create.add_argument('--username', required=True)
create.add_argument('--role', choices=('editor', 'viewer'), default='viewer')
sub.add_parser('list')
args = parser.parse_args()
auth = AuthStore(args.root / '.local/accounts.sqlite3')
try:
    if args.action == 'list':
        for row in auth.connection.execute('SELECT username, role, enabled FROM users ORDER BY id'):
            print(f"{row['username']}\t{row['role']}\t{'enabled' if row['enabled'] else 'disabled'}")
    else:
        password = getpass.getpass('密码（至少 8 位，需包含字母和数字）：')
        if password != getpass.getpass('再次输入密码：'):
            parser.error('两次密码不一致。')
        try:
            user = auth.create_user(args.username, password, args.role)
        except ValueError as error:
            parser.error(str(error))
        print(user['username'])
finally:
    auth.close()
