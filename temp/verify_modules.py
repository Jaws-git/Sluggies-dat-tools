import re, os

repo = os.getcwd()
text = open(repo + '/.clinerules', 'r', errors='replace').read()
candidates = re.findall(r'`([^`]+)`', text)
print('Total backtick tokens:', len(candidates))

seen = set()
missing = []
found = 0
checked = 0
for c in candidates:
    c = c.strip()
    if not c or c in seen:
        continue
    seen.add(c)
    checked += 1
    if os.path.isfile(os.path.join(repo, c)):
        found += 1
        continue
    for sub in ['SluggiesTools','Hammerspace','InplacePatcher','Roster','GameOptions','Gameplay','CustomCpu','AutoPicker','Captains','Bench','StatEditor','Chemistry','Sound','Dol','Icons','Dolphin-x64','Philenarion Stat Editor','_Sluggers Characters Beta External Tool','BlenderAddonSrc','_build','tests','Debug','temp']:
        p = os.path.join(repo, sub, c + '.py')
        if os.path.isfile(p):
            found += 1
            break
    else:
        missing.append(c)

print('Checked tokens:', checked)
print('Found on disk:', found)
print('Missing:', len(missing))
for m in sorted(missing):
    print('  MISSING:', m)
