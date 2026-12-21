import re, os

repo = os.getcwd()
text = open(repo + '/.clinerules', 'r', errors='replace').read()
lines = text.splitlines()
checked = 0
missing = []
found = 0
subs = ['SluggiesTools','SluggiesTools/Hammerspace','SluggiesTools/InplacePatcher','SluggiesTools/Roster','SluggiesTools/GameOptions','SluggiesTools/Gameplay','SluggiesTools/CustomCpu','SluggiesTools/AutoPicker','SluggiesTools/Captains','SluggiesTools/Bench','SluggiesTools/StatEditor','SluggiesTools/Chemistry','SluggiesTools/Sound','SluggiesTools/Dol','SluggiesTools/Icons','BlenderAddonSrc','_build','tests','Debug']
for ln in lines:
    for tok in re.findall(r'`([^`]*)`', ln):
        if ' ' in tok or '\n' in tok:
            continue
        # Only real module files we care about: .py tokens
        if not tok.endswith('.py'):
            continue
        checked += 1
        if os.path.isfile(os.path.join(repo, tok)):
            found += 1
            continue
        base = tok
        for sub in subs:
            p = os.path.join(repo, sub, base)
            if os.path.isfile(p):
                found += 1
                break
        else:
            missing.append(tok)
print('Module .py tokens checked:', checked)
print('Found on disk:', found, 'Missing:', len(missing))
for m in sorted(missing):
    print('  MISSING:', repr(m))
