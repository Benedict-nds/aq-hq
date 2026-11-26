"""Classify old credentials without replacing hashes or changing identity links."""
import os
import sqlite3
import subprocess
import sys
from pathlib import Path


def test_native_upgrade_preserves_owner_oauth_accounts_and_memberships(tmp_path):
    backend=Path(__file__).resolve().parents[1]
    path=tmp_path/'native-upgrade.db'
    env={**os.environ,'DATABASE_URL':'sqlite:///'+str(path)}
    def run(*args):
        result=subprocess.run([sys.executable,'-m','alembic',*args],cwd=backend,env=env,capture_output=True,text=True)
        assert result.returncode==0,result.stderr
    run('upgrade','0005')
    with sqlite3.connect(path) as db:
        for uid,email,role in [('owner','owner@example.com','owner'),('oauth-only','oauth@example.test','member'),('native','native@example.test','viewer')]:
            db.execute('INSERT INTO users (id,email,password_hash,email_verified) VALUES (?,?,?,?)',(uid,email,'preserve-existing-hash-'+uid,True))
            db.execute("INSERT INTO memberships (id,workspace_id,user_id,role,status,agent_enabled,agent_epoch,version) VALUES (?,'workspace',?,?,'active',1,1,1)",(uid+'-membership',uid,role))
        for uid in ('owner','oauth-only'):
            db.execute('INSERT INTO oauth_identities (id,issuer,subject,user_id,enabled) VALUES (?,?,?,?,1)',(uid+'-identity','https://issuer.example/','auth0|'+uid,uid))
        before={table:db.execute('SELECT * FROM '+table+' ORDER BY id').fetchall() for table in ('users','memberships','oauth_identities')}
    run('upgrade','head');run('check')
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT id,email,password_hash,email_verified FROM users ORDER BY id').fetchall()==before['users']
        for table in ('memberships','oauth_identities'):assert db.execute('SELECT * FROM '+table+' ORDER BY id').fetchall()==before[table]
        assert dict(db.execute('SELECT id,local_password_enabled FROM users'))=={'owner':1,'oauth-only':0,'native':1}
        assert db.execute('PRAGMA foreign_key_check').fetchall()==[]
    run('downgrade','0005')
    with sqlite3.connect(path) as db:assert db.execute('SELECT * FROM users ORDER BY id').fetchall()==before['users']
    run('upgrade','head');run('check')
