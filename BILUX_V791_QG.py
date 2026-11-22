"""Correctif iPhone BILUX V7.9.1 : QG et accès direct à la séance."""
from pathlib import Path
import difflib
import plistlib
import re
import subprocess
import sys

def once(text, old, new):
    if text.count(old) != 1:
        sys.exit("Source inattendue : " + old[:90])
    return text.replace(old, new, 1)

path = Path("BiluxIOS/BiluxScreens.swift")
if not path.is_file():
    sys.exit("Lance le script dans le dossier qui contient codemagic.yaml.")
old = path.read_text()
if "private struct V791QGActions: View" in old:
    print("Correctif QG déjà installé.")
    sys.exit(0)
s = once(old, 'V79Today(selectedTab: $selected)', 'HomeScreen(selectedTab: $selected)')
start = s.index('struct HomeScreen: View')
end = s.index('struct SportScreen: View', start)
home = once(s[start:end], '                    heroPanel\n', '                    heroPanel\n                    V791QGActions()\n')
s = s[:start] + home + s[end:]

start = s.index('private struct V79Today: View')
end = s.index('private struct V79ExerciseChoice:', start)
card = s[start:end]
a = card.index('                    NavigationLink { V79ExerciseChoice() }')
b = card.index('                    action("Ouvrir le QG"', a)
actions = card[a:b].replace('V79ExerciseChoice()', 'V70NuclearForge(v791Quick: true)')
actions = '\n'.join(line[8:] for line in actions.splitlines())
head = card[:card.index('    var body: some View')]
head = head.replace('V79Today', 'V791QGActions').replace('    @Binding var selectedTab: Int\n','').replace('case meal, checkin, headquarters','case meal, checkin')
tail = card[card.index('        .sheet(item: $sheet)'):]
tail = tail.replace('            case .headquarters: HomeScreen(selectedTab: $selectedTab)\n','').replace('        .onChange(of: selectedTab) { value in if value != 0 { sheet = nil } }\n','')
s = s[:start] + head + '    var body: some View {\n        VStack(alignment: .leading, spacing: 12) {\n' + actions + '\n        }\n' + tail + s[end:]

s = once(s,'    var v79Name: String? = nil\n    var v79Previous: WorkoutSet? = nil\n    @State private var v79Opened = false','    var v791Quick = false\n    @State private var choosingExercise = false')
s = once(s,'                if v79Name == nil {','                if !v791Quick {')
a = s.index('        .onAppear {\n            guard !v79Opened')
b = s.index('\n        }',a)+len('\n        }')
s = s[:a]+'''        .sheet(isPresented: $choosingExercise) {
            NavigationStack {
                V79ExerciseChoice { name, previous in
                    let untouched = exerciseName.isEmpty && draftSets.count == 1 &&
                        draftSets[0].reps == V70DraftSet().reps &&
                        draftSets[0].weight == V70DraftSet().weight
                    exerciseName = name
                    if untouched, let previous {
                        draftSets = [V70DraftSet(reps: String(previous.reps), weight: String(previous.weight))]
                    }
                    choosingExercise = false
                }
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Fermer") { choosingExercise = false }
                    }
                }
            }
        }'''+s[b:]
field='                        TextField("Nom de l\'exercice", text: $exerciseName)'
s = once(s,field,'''                        if v791Quick {
                            Button { choosingExercise = true } label: {
                                Label("Choisir un exercice", systemImage: "chevron.down")
                            }
                        }
'''+field)
s = once(s, 'private struct V79ExerciseChoice: View {', 'private struct V79ExerciseChoice: View {\n    let choose: (String, WorkoutSet?) -> Void')
s = once(s,'        NavigationLink {\n            V70NuclearForge(v79Name: name, v79Previous: previous)\n        } label: {','        Button { choose(name, previous) } label: {')
s = once(s,'        .navigationTitle("Séance libre")\n    }\n    private func row','        .navigationTitle("Choisir un exercice")\n    }\n    private func row')
changes = {path: (old, s)}
versions = set()
for target in ('BiluxIOS','BiluxWatch','BiluxWatchWidget'):
    p = Path(target)/'Info.plist'
    content = p.read_text()
    v = int(plistlib.loads(content.encode())['CFBundleVersion'])
    versions.add(v)
    new,count = re.subn(r'(<key>CFBundleVersion</key>\s*<(?:string|integer)>)'+str(v)+r'(?=</)',lambda m:m[1]+str(v+1), content)
    if count != 1: sys.exit('Version de build illisible : '+str(p))
    changes[p] = content,new
if len(versions) != 1: sys.exit('Numéros de build désynchronisés.')
p = Path('BiluxIOS.xcodeproj/project.pbxproj')
content = p.read_text()
changes[p] = content,content.replace(f'CURRENT_PROJECT_VERSION = {v};',f'CURRENT_PROJECT_VERSION = {v+1};')
patch=''.join(''.join(difflib.unified_diff(a.splitlines(True),b.splitlines(True),'a/'+str(p),'b/'+str(p))) for p,(a,b) in changes.items()).encode()
subprocess.run(['git','apply','--check','-'],input=patch,check=True)
if '--check' not in sys.argv:
    subprocess.run(['git','apply','-'],input=patch,check=True)
print(f'QG → Séance libre · build {v+1} · '+('vérifié' if '--check' in sys.argv else 'appliqué'))
