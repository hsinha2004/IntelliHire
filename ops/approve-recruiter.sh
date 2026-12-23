#!/bin/sh
# Lets a recruiter's jobs reach candidates (new recruiters start hidden, so nobody can sign up to collect CVs).
# Usage on the server:  ~/IntelliHire/ops/approve-recruiter.sh recruiter@company.com
#        list pending:   ~/IntelliHire/ops/approve-recruiter.sh
#        take it back:   ~/IntelliHire/ops/approve-recruiter.sh recruiter@company.com withdraw
set -eu
cd "$(dirname "$0")/.."
sudo docker compose exec -T backend python -c "
import sys
from core import users_collection as u
email = sys.argv[1].strip().lower() if len(sys.argv) > 1 else ''
if not email:
    for r in u.find({'role': 'recruiter', 'approved': {'\$ne': True}}, {'email': 1, 'name': 1, 'created_at': 1}):
        print('waiting:', r['email'], '-', r.get('name'), '- signed up', r.get('created_at'))
    sys.exit()
approved = sys.argv[2:] != ['withdraw']
res = u.update_one({'email': email, 'role': 'recruiter'}, {'\$set': {'approved': approved}})
print(('approved' if approved else 'approval taken back:') if res.matched_count else 'no recruiter with that email', email)
" "$@"
