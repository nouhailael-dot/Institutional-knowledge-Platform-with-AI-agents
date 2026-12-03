"""Generates migration 003 (reference lists) of the new database, read-only from the live one.

Run from the repository root (reads DATABASE_URL from .env through src.db):
    .venv/bin/python ghus-backend/scripts/new_database/make_003_reference_data.py

Copies the 12 categories and their active types, the 50 states + DC with their regions
and other spellings, and the Census 2025 cities with coordinates. Sectors are left out
until their names are decided. Writes 003_reference_data.sql and its rollback.
"""
import sys, re, collections
sys.path=[p for p in sys.path if 'ghus-backend' not in p]
sys.path.insert(0,'.')
from dotenv import load_dotenv; load_dotenv()
from src.db import get_readonly_connection
c=get_readonly_connection(); cur=c.cursor()
D='ghus-backend/migrations/proposed/new_database/'
def lit(v):
    if v is None: return 'NULL'
    if isinstance(v,bool): return 'true' if v else 'false'
    if isinstance(v,(int,)): return str(v)
    if isinstance(v,list): return "ARRAY["+", ".join(lit(x) for x in v)+"]" if v else "'{}'"
    import decimal
    if isinstance(v,decimal.Decimal): return str(v)
    return "'"+str(v).replace("'","''")+"'"
SUF=re.compile(r'\s+(\(balance\)|city and borough|unified government|consolidated government|metropolitan government|urban county|municipality|borough|city|town|village|CDP|township|plantation|corporation|comunidad|zona urbana)$')
def clean(n):
    prev=None
    while prev!=n: prev=n; n=SUF.sub('',n)
    return n
out=["-- 003 Reference lists: the 12 categories and their active types, the 50 states + DC",
"-- with regions and other spellings, and the US cities with coordinates (Census 2025).",
"-- Copied read-only from the live database on 3 Dec 2026. Sectors are left for later",
"-- (their names are still to be decided). Rollback: rollback/003_reference_data.sql.",
"BEGIN;","",
"-- Fix to 002: the Census list has 84 pairs of different places with the same name in one",
"-- state (two 'Mount Olive CDP' in Alabama), so a name is not unique per state; the Census",
"-- ID (census_geoid) stays unique.",
"ALTER TABLE directory.us_city DROP CONSTRAINT us_city_state_code_census_name_key;",""]
cur.execute("select display_name,category_code,description,sort_order from public.actor_category_definition where active order by sort_order")
cats={}
rows=cur.fetchall()
out.append("INSERT INTO directory.category (name, code, definition, sort_order) VALUES")
out.append(",\n".join("  (%s, %s, %s, %s)"%tuple(map(lit,r)) for r in rows)+";\n")
for r in rows: cats[r[1]]=r[0]
cur.execute("select category_code,display_name,type_code,definition,is_other,sort_order from public.actor_category_type_definition where active order by category_code,sort_order")
trows=cur.fetchall()
out.append("INSERT INTO directory.category_type (category, name, code, definition, is_other, sort_order) VALUES")
out.append(",\n".join("  (%s, %s, %s, %s, %s, %s)"%tuple(map(lit,(cats[r[0]],)+r[1:])) for r in trows)+";\n")
cur.execute("select state_code,alias from public.us_state_alias order by 1,2")
al=collections.defaultdict(list)
for s,a in cur.fetchall(): al[s].append(a)
cur.execute("select s.state_code,s.state_name,r.display_name,s.is_district from public.region_state s join public.region_definition r using(region_code) order by 1")
srows=cur.fetchall()
out.append("INSERT INTO directory.state (state_code, name, region, other_spellings, is_district) VALUES")
out.append(",\n".join("  (%s, %s, %s, %s::text[], %s)"%(lit(r[0]),lit(r[1]),lit(r[2]),lit(al[r[0]]),lit(r[3])) for r in srows)+";\n")
cur.execute("select state_code,place_name,normalized_city,latitude,longitude,geoid,source_url from public.us_city_coord order by state_code,place_name")
crows=cur.fetchall(); bad=0
vals=[]
for st,pn,norm,la,lo,g,u in crows:
    nm=clean(pn)
    if nm.lower()!=norm: bad+=1
    vals.append("  (%s, %s, %s, %s, %s, %s, %s, %s)"%tuple(map(lit,(st,nm,pn,norm,la,lo,g,u))))
for i in range(0,len(vals),1000):
    out.append("INSERT INTO directory.us_city (state_code, name, census_name, normalized_name, latitude, longitude, census_geoid, source_url) VALUES")
    out.append(",\n".join(vals[i:i+1000])+";\n")
out.append("COMMIT;")
open(D+'003_reference_data.sql','w').write("\n".join(out)+"\n")
open(D+'rollback/003_reference_data.sql','w').write("-- Rollback of 003: empties the four reference lists.\nBEGIN;\nDELETE FROM directory.us_city;\nDELETE FROM directory.state;\nDELETE FROM directory.category_type;\nDELETE FROM directory.category;\nALTER TABLE directory.us_city ADD CONSTRAINT us_city_state_code_census_name_key UNIQUE (state_code, census_name);\nCOMMIT;\n")
print('categories',len(rows),'types',len(trows),'states',len(srows),'aliases',sum(map(len,al.values())),'cities',len(crows),'name!=normalized',bad)
