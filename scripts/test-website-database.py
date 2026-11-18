"""Build and test only a disposable database; never migrate the configured ECUSA database."""
import os
import re
import subprocess
import uuid
from pathlib import Path
import pyodbc

root = Path(__file__).resolve().parents[1]
name = 'ECUSA_WebsiteLeads_Test_' + uuid.uuid4().hex[:12]
assert re.fullmatch(r'ECUSA_WebsiteLeads_Test_[0-9a-f]{12}', name)
base = 'DRIVER={ODBC Driver 18 for SQL Server};SERVER=localhost;Trusted_Connection=yes;Encrypt=yes;TrustServerCertificate=yes;'
admin = pyodbc.connect(base + 'DATABASE=master;', autocommit=True, timeout=10)
created = False
try:
    admin.execute('CREATE DATABASE [' + name + ']')
    created = True
    print('Created disposable SQL test database.', flush=True)
    with pyodbc.connect(base + 'DATABASE=' + name + ';', autocommit=True, timeout=10) as connection:
        connection.execute("CREATE SCHEMA lead_scraper")
        # Empty Python-owned dependency used only by legacy .NET data migrations.
        connection.execute("CREATE TABLE lead_scraper.jobs(id uniqueidentifier PRIMARY KEY,company_id uniqueidentifier NULL,owner_user_id uniqueidentifier NULL,business_types nvarchar(max) NULL)")
        runner = (root / 'Backend/Data/DatabaseMigrationRunner.cs').read_text()
        migrations = sorted(p for p in (root / 'Backend/Database').glob('*.sql') if int(p.name[:3]) <= 22 and not p.name.startswith(('003_', '019_')))
        migrations += [root / 'Backend/Database' / file for file in re.findall(r'"(\d{3}_[^"]+\.sql)"', runner)]
        for file in migrations:
            for batch in re.split(r'^\s*GO\s*$', file.read_text(encoding='utf-8-sig'), flags=re.MULTILINE | re.IGNORECASE):
                if batch.strip():
                    cursor = connection.execute(batch)
                    while cursor.nextset():
                        pass
            if file.name.startswith('001_'):
                connection.execute("INSERT auth.users(email,username,full_name,password_hash,is_active,must_change_password) VALUES('schema-test@example.invalid','schema-test','Schema test','not-a-login-hash',1,0)")
            print('Applied ' + file.name, flush=True)
        # Re-run the new migration to prove deployment is repeatable.
        cursor = connection.execute((root / 'Backend/Database/055_website_leads.sql').read_text())
        while cursor.nextset():
            pass
    environment = os.environ.copy()
    environment['ECUSA_TEST_CONNECTION_STRING'] = 'Server=localhost;Database=' + name + ';Integrated Security=True;Encrypt=True;TrustServerCertificate=True;'
    completed = subprocess.run(['dotnet', 'test', 'Backend.Tests/Backend.Tests.csproj', '--no-restore', '--nologo', '--verbosity', 'quiet', '--logger', 'trx;LogFileName=website-sql.trx'], cwd=root, env=environment)
    if completed.returncode:
        raise RuntimeError('Disposable database tests failed; inspect the test output above.')
finally:
    if created:
        admin.execute('ALTER DATABASE [' + name + '] SET SINGLE_USER WITH ROLLBACK IMMEDIATE')
        admin.execute('DROP DATABASE [' + name + ']')
        print('Removed disposable SQL test database.', flush=True)
    admin.close()
