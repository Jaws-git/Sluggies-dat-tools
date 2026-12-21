import re, os

repo = os.getcwd()
text = open(repo + '/.clinerules', 'r', errors='replace').read()
# Only single-line backtick tokens that look like identifiers/paths
lines = text.splitlines()
checked = 0
missing = []
found = 0
for ln in lines:
    for tok in re.findall(r'`([^`]*)`', ln):
        if ' ' in tok or '\n' in tok:
            continue
        checked += 1
        if os.path.isfile(os.path.join(repo, tok)):
            found += 1
            continue
        for sub in ['SluggiesTools','Hammerspace','InplacePatcher','Roster','GameOptions','Gameplay','CustomCpu','AutoPicker','Captains','Bench','StatEditor','Chemistry','Sound','Dol','Icons','BlenderAddonSrc','_build','tests','_docs','Dolphin-x64','Philenarion Stat Editor','_Sluggers Characters Beta External Tool']:
            if os.path.isfile(os.path.join(repo, sub, tok + '.py')):
                found += 1
                break
            # also allow tokens already ending in .py
            if tok.endswith('.py') and os.path.isfile(os.path.join(repo, sub, tok)):
                found += 1
                break
        else:
            missing.append(tok)
print('Single-line tokens checked:', checked)
print('Found:', found, 'Missing:', len(missing))
for m in sorted(missing):
    print('  MISSING:', repr(m))
