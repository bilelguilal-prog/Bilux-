"""BILUX 8.1 · Ma séance · installation depuis 7.9.1, 7.9.2 ou 8.0."""
from argparse import ArgumentParser
from pathlib import Path
import difflib
import plistlib
import re
import subprocess


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise SystemExit("Source iPhone inattendue. Repère : " + old[:80])
    return source.replace(old, new, 1)


DRAFT = """
private struct V792Draft: Codable {
    var id: UUID
    var date: Date
    var duration: String
    var notes: String
    var effort: Int
    var exerciseName: String
    var sets: [V70DraftSet]
    var prepared: [WorkoutExercise]
    var restUntil: Date?

    func encoded() throws -> Data {
        let encoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        return try encoder.encode(self)
    }

    static let availabilityChanged = Notification.Name("BILUXFreeWorkoutAvailabilityChanged")

    static func location() throws -> URL {
        let directory = try FileManager.default.url(for: .applicationSupportDirectory,
            in: .userDomainMask, appropriateFor: nil, create: true)
        return directory.appendingPathComponent("bilux-free-workout-v1.json")
    }

    static func stored() throws -> Data? {
        do { return try Data(contentsOf: location()) }
        catch let error as CocoaError where error.code == .fileReadNoSuchFile { return nil }
    }

    // All calls are made synchronously from SwiftUI actions on the main thread.
    static func replace(_ previous: Data?, with next: Data?) throws {
        guard try stored() == previous else { throw CocoaError(.fileWriteUnknown) }
        if let next {
            try next.write(to: location(), options: [.atomic, .completeFileProtection])
        } else if previous != nil {
            try FileManager.default.removeItem(at: location())
        }
        if (previous == nil) != (next == nil) {
            NotificationCenter.default.post(name: availabilityChanged, object: nil)
        }
    }
}

"""
STATES = r"""
    @Environment(\.scenePhase) private var draftScenePhase
    @State private var draftID = UUID()
    @State private var draftLoaded = false
    @State private var draftClosed = false
    @State private var lastDraftBytes: Data?
    @State private var openingDate = Date()
    @State private var confirmingDiscard = false
"""
METHODS = r"""
    private var currentDraft: V792Draft {
        V792Draft(id: draftID, date: sessionDate, duration: duration, notes: notes,
                  effort: rpe, exerciseName: exerciseName, sets: draftSets,
                  prepared: prepared, restUntil: restUntil)
    }

    private var draftHasInput: Bool {
        !exerciseName.isEmpty || !prepared.isEmpty || !notes.isEmpty ||
        duration != "60" || rpe != 6 || restUntil != nil ||
        !Calendar.current.isDate(sessionDate, inSameDayAs: openingDate) ||
        draftSets.count != 1 || draftSets.first?.reps != V70DraftSet().reps ||
        draftSets.first?.weight != V70DraftSet().weight
    }

    private var draftChanges: Data? {
        guard v791Quick, draftLoaded, !draftClosed, !saved else { return nil }
        return try? currentDraft.encoded()
    }

    private func alreadyLogged(_ id: UUID) -> Bool {
        journal.safeSnapshotData?.workouts.contains { $0.id == id } == true
    }

    private func openDraft() {
        guard v791Quick, !draftLoaded, !draftClosed else { return }
        do {
            if let bytes = try V792Draft.stored() {
                let item = try JSONDecoder().decode(V792Draft.self, from: bytes)
                if alreadyLogged(item.id) {
                    try V792Draft.replace(bytes, with: nil)
                } else {
                    draftID = item.id
                    sessionDate = item.date
                    duration = item.duration
                    notes = item.notes
                    rpe = item.effort
                    exerciseName = item.exerciseName
                    draftSets = item.sets
                    prepared = item.prepared
                    restUntil = item.restUntil.flatMap { $0 > Date() ? $0 : nil }
                    lastDraftBytes = bytes
                }
            }
            openingDate = sessionDate
            draftLoaded = true
        } catch {
            errorText = "Impossible d’ouvrir le brouillon. Reviens au QG puis réessaie."
        }
    }

    @discardableResult
    private func keepDraft() -> Bool {
        guard v791Quick, !saved, !draftClosed else { return true }
        guard draftLoaded else { return false }
        guard lastDraftBytes != nil || draftHasInput else { return true }
        do {
            let bytes = try currentDraft.encoded()
            guard bytes != lastDraftBytes else { return true }
            try V792Draft.replace(lastDraftBytes, with: bytes)
            lastDraftBytes = bytes
            return true
        } catch {
            errorText = "Le brouillon n’a pas pu être mis à jour sur cet iPhone."
            return false
        }
    }

    private func discardDraft() {
        do {
            try V792Draft.replace(lastDraftBytes, with: nil)
            draftClosed = true
            dismiss()
        } catch {
            errorText = "Le brouillon n’a pas pu être effacé."
        }
    }
"""
LIFECYCLE = r"""
        .onAppear(perform: openDraft)
        .onChange(of: draftChanges) { _ in keepDraft() }
        .onChange(of: draftScenePhase) { phase in
            if phase != .active { keepDraft() }
        }
        .onDisappear { keepDraft() }
        .confirmationDialog("Abandonner cette séance libre ?", isPresented: $confirmingDiscard) {
            Button("Effacer le brouillon", role: .destructive) { discardDraft() }
            Button("Annuler", role: .cancel) {}
        }
"""
QG = """
    @State private var resumableWorkout: UUID?

    private func refreshDraft() {
        guard let bytes = try? V792Draft.stored(),
              let item = try? JSONDecoder().decode(V792Draft.self, from: bytes) else {
            resumableWorkout = nil
            return
        }
        resumableWorkout = journal.safeSnapshotData?.workouts.contains { $0.id == item.id } == true
            ? nil : item.id
    }
"""


def update_screen(source):
    source = replace_once(source, "private struct V70DraftSet: Identifiable {",
                          "private struct V70DraftSet: Codable, Identifiable {")
    start = source.index("private struct V70NuclearForge: View")
    end = source.index("private struct V70NuclearAnalytics: View", start)
    forge = source[start:end]
    mark = "    @State private var choosingExercise = false"
    forge = replace_once(forge, mark, mark + STATES)
    mark = "    private func prefillFromProgram()"
    forge = replace_once(forge, mark, METHODS + "\n" + mark)
    mark = "        .onAppear(perform: prefillFromProgram)"
    forge = replace_once(forge, mark, mark + LIFECYCLE)
    mark = '        .navigationTitle("La Forge")'
    forge = replace_once(forge, mark, '        .disabled(v791Quick && !draftLoaded)\n' + mark)
    mark = '                        Text("Une seule séance est ajoutée au journal.'
    forge = replace_once(forge, mark, '''                        if v791Quick && (lastDraftBytes != nil || draftHasInput) {
                            Button("Abandonner le brouillon", role: .destructive) {
                                confirmingDiscard = true
                            }
                        }
''' + mark)
    mark = "        let savedWorkout = WorkoutSession(date: sessionDate,"
    forge = replace_once(forge, mark, """        if v791Quick {
            guard keepDraft() else { return }
            if alreadyLogged(draftID) {
                draftClosed = true
                saved = true
                return
            }
        }
        let savedWorkout = WorkoutSession(id: v791Quick ? draftID : UUID(), date: sessionDate,""")
    mark = "        journal.add(savedWorkout)"
    forge = replace_once(forge, mark, mark + """
        if v791Quick {
            guard alreadyLogged(draftID) else {
                errorText = "Le journal n’a pas enregistré la séance. Ton brouillon est conservé."
                return
            }
            draftClosed = true
            // A committed UUID is also checked on reopening after an interruption.
            try? V792Draft.replace(lastDraftBytes, with: nil)
        }""")
    source = source[:start] + DRAFT + forge + source[end:]
    start = source.index("private struct V791QGActions: View")
    end = source.index("private struct V79ExerciseChoice:", start)
    qg = source[start:end]
    mark = "    var body: some View"
    qg = replace_once(qg, mark, QG + "\n" + mark)
    mark = 'Label("Séance libre", systemImage: "dumbbell.fill")'
    qg = replace_once(qg, mark, 'Label(resumableWorkout == nil ? "Séance libre" : "Reprendre ma séance", systemImage: "dumbbell.fill")')
    mark = "        .sheet(item: $sheet)"
    qg = replace_once(qg, mark, "        .onAppear(perform: refreshDraft)\n"
                      "        .onReceive(NotificationCenter.default.publisher(for: V792Draft.availabilityChanged)) { _ in refreshDraft() }\n" + mark)
    return source[:start] + qg + source[end:]


once = replace_once

MODEL = r'''
// BILUX 8.0 · rapprochement des enregistrements locaux
extension WorkoutSession {
    func represents(_ key: UUID) -> Bool {
        id == key || combinedIDs?.contains(key) == true
    }

    var hasLiveData: Bool {
        liveReport != nil || notes.hasPrefix("Nuclear Live") ||
        notes.hasPrefix("Récupération V7.6.1 depuis Apple Santé")
    }

    func sameSnapshot(as other: WorkoutSession) -> Bool {
        let encoder = JSONEncoder()
        encoder.outputFormatting = .sortedKeys
        guard let a = try? encoder.encode(self), let b = try? encoder.encode(other) else { return false }
        return a == b
    }
}

struct BiluxMergeBackup: Codable {
    let first: WorkoutSession
    let second: WorkoutSession
    let result: WorkoutSession
}

struct BiluxSessionPair {
    let primary: WorkoutSession
    let secondary: WorkoutSession
    let fromDraft: Bool

    init(_ first: WorkoutSession, _ second: WorkoutSession, fromDraft: Bool) {
        let swap = !fromDraft && !first.hasLiveData && second.hasLiveData
        primary = swap ? second : first
        secondary = swap ? first : second
        self.fromDraft = fromDraft
    }

    enum SeriesChoice: String, CaseIterable {
        case primary = "Première fiche"
        case secondary = "Deuxième fiche"
        case both = "Les deux"
    }

    var needsChoice: Bool {
        !primary.exercises.isEmpty && !secondary.exercises.isEmpty
    }

    func combined(_ choice: SeriesChoice) -> WorkoutSession {
        var result = primary
        var ids = Set(primary.combinedIDs ?? [])
        ids.formUnion(secondary.combinedIDs ?? [])
        ids.insert(secondary.id)
        ids.remove(primary.id)
        result.combinedIDs = ids.sorted { $0.uuidString < $1.uuidString }
        if !primary.hasLiveData {
            result.durationMinutes = max(primary.durationMinutes, secondary.durationMinutes)
        }
        result.rpe = secondary.rpe ?? primary.rpe
        let extra = secondary.notes.trimmingCharacters(in: .whitespacesAndNewlines)
        if !extra.isEmpty && extra != primary.notes.trimmingCharacters(in: .whitespacesAndNewlines) {
            result.notes = [primary.notes, extra].filter { !$0.isEmpty }.joined(separator: "\n")
        }
        if let old = primary.rpe, let new = secondary.rpe, old != new {
            result.notes += (result.notes.isEmpty ? "" : "\n") + "Effort de la première fiche : \(old)/10"
        }
        if primary.exercises.isEmpty || (needsChoice && choice == .secondary) {
            result.exercises = secondary.exercises
        } else if needsChoice && choice == .both {
            var setIDs = Set(primary.exercises.flatMap { $0.sets.map(\.id) })
            var exerciseIDs = Set(primary.exercises.map(\.id))
            for var exercise in secondary.exercises {
                exercise.sets = exercise.sets.filter { setIDs.insert($0.id).inserted }
                guard !exercise.sets.isEmpty else { continue }
                if !exerciseIDs.insert(exercise.id).inserted { exercise.id = UUID() }
                result.exercises.append(exercise)
            }
        }
        return result
    }
}
'''

STORE = r'''
@MainActor
extension BiluxStore {
    func combineSessions(_ pair: BiluxSessionPair, choice: BiluxSessionPair.SeriesChoice) throws {
        guard var next = safeSnapshotData,
              let i = next.workouts.firstIndex(where: { $0.id == pair.primary.id }),
              next.workouts[i].sameSnapshot(as: pair.primary),
              !pair.primary.represents(pair.secondary.id),
              !pair.secondary.represents(pair.primary.id) else { throw CocoaError(.fileWriteUnknown) }
        let result = pair.combined(choice)
        guard result.exercises.count <= 25 else { throw CocoaError(.fileWriteUnknown) }
        if pair.fromDraft {
            guard !next.workouts.contains(where: { $0.represents(pair.secondary.id) }),
                  pair.primary.hasLiveData else { throw CocoaError(.fileWriteUnknown) }
        } else {
            guard let other = next.workouts.first(where: { $0.id == pair.secondary.id }),
                  other.sameSnapshot(as: pair.secondary) else { throw CocoaError(.fileWriteUnknown) }
            next.lastSessionMerge = BiluxMergeBackup(first: pair.primary, second: other, result: result)
        }
        next.workouts[i] = result
        if !pair.fromDraft { next.workouts.removeAll { $0.id == pair.secondary.id } }
        try persist(next)
    }

    func undoSessionMerge(_ backup: BiluxMergeBackup) throws {
        guard var next = safeSnapshotData,
              let latest = next.lastSessionMerge,
              latest.result.sameSnapshot(as: backup.result),
              let i = next.workouts.firstIndex(where: { $0.id == latest.result.id }),
              next.workouts[i].sameSnapshot(as: latest.result),
              latest.first.id == latest.result.id,
              latest.second.id != latest.first.id,
              latest.result.represents(latest.second.id),
              !next.workouts.contains(where: { $0.id == latest.second.id }) else {
            throw CocoaError(.fileWriteUnknown)
        }
        next.workouts[i] = latest.first
        next.workouts.insert(latest.second, at: i + 1)
        next.lastSessionMerge = nil
        try persist(next)
    }
}
'''

MERGE = r'''
// BILUX 8.0 · une seule fiche pour une séance
private struct BiluxMergeView: View {
    @EnvironmentObject private var journal: BiluxStore
    @Environment(\.dismiss) private var dismiss
    var draft: WorkoutSession? = nil
    var didAttach: (() -> Void)? = nil
    @State private var first: WorkoutSession?
    @State private var pair: BiluxSessionPair?
    @State private var choice: BiluxSessionPair.SeriesChoice?
    @State private var error = false
    @State private var undoPrompt = false

    private var sessions: [WorkoutSession] {
        journal.data.workouts.filter { item in
            guard let draft else { return true }
            return item.hasLiveData && Calendar.current.isDate(item.date, inSameDayAs: draft.date)
                && !item.notes.hasPrefix("Récupération V7.6.1 depuis Apple Santé")
        }.sorted { $0.date > $1.date }
    }

    var body: some View {
        NavigationStack {
            List {
                if let pair {
                    preview(pair)
                } else {
                    selection
                }
            }
            .navigationTitle(draft == nil ? "Fusionner" : "Associer au Live")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(pair == nil ? "Fermer" : "Retour") {
                        if pair == nil { dismiss() } else { pair = nil; choice = nil }
                    }
                }
            }
            .alert("Modification impossible", isPresented: $error) {
                Button("OK") { pair = nil; first = nil; choice = nil }
            } message: {
                Text("Vérifie que les séances sont toujours à jour et que le journal est accessible.")
            }
        }
    }

    @ViewBuilder private var selection: some View {
        if let draft {
            Section {
                Text("Termine le Live sur la Watch et sélectionne sa fiche du \(BiluxFormat.day(draft.date)). Tes séries restent en brouillon jusque-là.")
                if sessions.isEmpty {
                    Label("En attente de la Watch", systemImage: "applewatch")
                }
            }
        } else if let backup = journal.data.lastSessionMerge,
                  journal.data.workouts.contains(where: { $0.id == backup.result.id && $0.sameSnapshot(as: backup.result) }) {
            Section {
                Button("Annuler la dernière fusion") { undoPrompt = true }
                    .confirmationDialog("Rétablir les deux fiches du \(BiluxFormat.day(backup.result.date)) ?",
                                        isPresented: $undoPrompt, titleVisibility: .visible) {
                        Button("Rétablir les deux fiches") {
                            do { try journal.undoSessionMerge(backup); dismiss() }
                            catch { self.error = true }
                        }
                        Button("Fermer", role: .cancel) {}
                    }
            }
        }
        Section(draft != nil ? "Lives reçus" : (first == nil ? "Choisis une séance" : "Choisis son doublon")) {
            if draft == nil && sessions.count < 2 { Text("Il faut deux séances pour les fusionner.") }
            ForEach(sessions) { workout in
                Button {
                    if let draft {
                        pair = BiluxSessionPair(workout, draft, fromDraft: true)
                    } else if let selected = first, selected.id != workout.id {
                        pair = BiluxSessionPair(selected, workout, fromDraft: false)
                    } else {
                        first = first == nil ? workout : nil
                    }
                } label: {
                    HStack {
                        summary(workout)
                        Spacer()
                        if first?.id == workout.id { Image(systemName: "checkmark.circle.fill").foregroundStyle(Nuclear.gold) }
                    }.contentShape(Rectangle())
                }.buttonStyle(.plain)
            }
        }
    }

    private func summary(_ session: WorkoutSession) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(session.activity + (session.hasLiveData ? " · Live" : "")).font(.headline)
            Text(session.date.formatted(date: .abbreviated, time: .shortened))
            let duration = session.id == draft?.id ? "" : "\(session.durationMinutes) min · "
            Text(duration + "\(session.exercises.reduce(0) { $0 + $1.sets.count }) séries")
                .foregroundStyle(.secondary)
            if !session.exercises.isEmpty {
                Text(session.exercises.map(\.name).joined(separator: " · ")).font(.caption)
            }
        }
    }

    @ViewBuilder private func details(_ title: String, _ workout: WorkoutSession) -> some View {
        Section(title) {
            summary(workout)
            ForEach(workout.exercises) { exercise in
                Text(exercise.name + " · " + exercise.sets.map {
                    "\($0.reps) × \($0.weight.formatted()) kg"
                }.joined(separator: " · ")).font(.caption)
            }
            if !workout.notes.isEmpty { Text(workout.notes).font(.caption) }
        }
    }

    @ViewBuilder private func preview(_ item: BiluxSessionPair) -> some View {
        let result = item.combined(choice ?? .primary)
        details("Première fiche", item.primary)
        details(item.fromDraft ? "Deuxième fiche · saisie iPhone" : "Deuxième fiche", item.secondary)
        if item.needsChoice {
            Section("Quelles séries garder ?") {
                ForEach(BiluxSessionPair.SeriesChoice.allCases, id: \.self) { option in
                    Button {
                        choice = option
                    } label: {
                        HStack {
                            Text(option.rawValue)
                            Spacer()
                            if choice == option { Image(systemName: "checkmark") }
                        }
                    }
                }
                Text("Choisis les deux si tu as saisi des séries différentes sur chaque fiche.").font(.caption)
            }
        }
        if !item.needsChoice || choice != nil {
            Section("Résultat dans BILUX") {
                summary(result)
                if let effort = result.rpe { Text("Effort retenu · \(effort)/10") }
                if result.hasLiveData {
                    Text("Durée et mesures de la première fiche conservées.").font(.caption)
                } else {
                    Text("La date de la première fiche et la durée la plus longue sont conservées.").font(.caption)
                }
                if item.primary.hasLiveData && item.secondary.hasLiveData {
                    Text("Les mesures du deuxième Live seront écartées dans BILUX.").foregroundStyle(.orange)
                }
                if result.exercises.count > 25 {
                    Text("La séance dépasse 25 exercices. Choisis une seule liste de séries.").foregroundStyle(.orange)
                } else {
                    Button(item.fromDraft ? "Associer ces séries au Live" : "Confirmer la fusion") {
                        do {
                            try journal.combineSessions(item, choice: choice ?? .primary)
                            didAttach?()
                            dismiss()
                        } catch { self.error = true }
                    }.tint(Nuclear.gold)
                }
            }
        }
    }
}
'''

def section(text, start, end, transform):
    a = text.index(start)
    b = text.index(end, a)
    return text[:a] + transform(text[a:b]) + text[b:]


def change_watch(s):
    # The Live screen is the only workout page in the Watch tab carousel.
    for view in ["V54WatchWorkoutView().tag(4)", "V76WatchForge().tag(7)"]:
        s = once(s, "            " + view + "\n", "")
    s = section(s, "                Button { selectedPage = 7 } label: {",
                "                // Quêtes uniquement depuis", lambda _: "")
    s = section(s, "                Button { selectedPage = 4 } label: {\n                    Label(\"FORGE MANUELLE\"",
                "                HStack(spacing: 4) {", lambda _: "")
    s = once(s, 'Text("NUCLEAR LIVE")', 'Text("MA SÉANCE")') if s.count('Text("NUCLEAR LIVE")') == 1 else s
    s = once(s, '        guard !inProgress else { return }', '''        guard !inProgress else { return }
        guard UserDefaults.standard.double(forKey: "bilux.watch.workout.start") <= 0 else {
            message = "Termine la séance manuelle avant de lancer le Live."
            return
        }''') if s.count('        guard !inProgress else { return }') == 1 else s
    s = once(s, '    func selectFreeExercise(_ name:', '''    func openSeriesForCurrentLive() {
        guard phase == .running || phase == .paused, forgeDraft == nil else { return }
        forgeDraft = V76ForgeDraft(day: V78Reactor.day([]))
    }

    func selectFreeExercise(_ name:''')
    s = once(s, '        if let draft = forgeDraft, !draft.payload.valid {',
             '        if let draft = forgeDraft, !(draft.isFree && draft.count == 0), !draft.payload.valid {')
    s = once(s, 'forgePayload: self.forgeDraft?.payload',
             'forgePayload: self.forgeDraft.flatMap { $0.count > 0 ? $0.payload : nil }')
    s = once(s, '.disabled(draft.count == 0)', '.disabled(!draft.isFree && draft.count == 0)')
    s = once(s, '    @State private var showV78Forge = false', '''    @State private var showV78Forge = false
    @AppStorage("bilux.watch.workout.start") private var manualStart: Double = 0
    @State private var manualEntry = false''')
    s = section(s, '                if !live.inProgress || live.forgeDraft != nil {',
                '                if !live.inProgress {', lambda _: '''                if live.phase == .running || live.phase == .paused {
                    Button {
                        live.openSeriesForCurrentLive()
                        showV78Forge = true
                    } label: {
                        Label("Saisir mes séries", systemImage: "dumbbell.fill")
                    }.buttonStyle(.borderedProminent).tint(V54ReactorTheme.gold)
                }
''')
    s = once(s, 'V54ReactorTitle(text: "NUCLEAR COMMAND · V6.2", symbol: "heart.fill")',
             '''V54ReactorTitle(text: "NUCLEAR LIVE", symbol: "heart.fill")
                    .sheet(isPresented: $showV78Forge) { V76WatchForge().environmentObject(bridge) }
                    .sheet(isPresented: $manualEntry) { V54WatchWorkoutView().environmentObject(bridge).disabled(live.inProgress) }''')
    a = s.index('private struct V61LiveWorkoutView: View')
    b = s.index('                    ForEach(V61LiveMode.allCases)', a)
    c = s.rindex('                    V54ReactorCard(accent: V54ReactorTheme.purple) {', a, b)
    settings = s[c:b]
    if 'maxReferenceBPM' not in settings:
        raise SystemExit("Réglages Watch non reconnus.")
    s = s[:c] + s[b:]
    a = s.index('Label("DÉMARRER LIVE"', a)
    b = s.index('\n                } else {', a)
    s = s[:b] + '''
                    .disabled(manualStart > 0)
                    if manualStart > 0 {
                        Button("Reprendre le chrono manuel") { manualEntry = true }
                    } else {
                        Button("Mes programmes et modèles") { showV78Forge = true }
                        Button("Chrono sans Live") { manualEntry = true }.font(.caption2)
                    }
''' + settings.rstrip() + s[b:]
    s = once(s, '                    Button("Séance libre") { startFree([]) }\n                        .buttonStyle(.borderedProminent).tint(V54ReactorTheme.gold)\n','')
    s = once(s, 'V54ReactorTitle(text: "FORGE LIVE · 5.0",', 'V54ReactorTitle(text: live.inProgress ? "MES SÉRIES" : "MES PROGRAMMES",')
    s = once(s, 'Une séance Nuclear Live est déjà en cours. Termine-la dans LIVE avant de lancer un programme.',
             'Reviens au Live pour saisir tes séries.')
    return s


def change_store(s):
    s = once(s, '        var updated = session\n', '''        var updated = session
        updated.combinedIDs = data.workouts[index].combinedIDs
''')
    s = once(s, 'guard recoveryReady, !data.workouts.contains(where: { $0.id == session.id })',
             'guard recoveryReady, !data.workouts.contains(where: { $0.represents(session.id) })')
    s = once(s, 'guard !candidate.workouts.contains(where: { $0.id == entry.id })',
             'guard !candidate.workouts.contains(where: { $0.represents(entry.id) })')
    s = once(s, '                candidate.workouts = Self.merged(candidate.workouts, current.workouts)', '''                let incomingAliases = Set(candidate.workouts.flatMap { $0.combinedIDs ?? [] })
                let currentAliases = Set(current.workouts.flatMap { $0.combinedIDs ?? [] })
                let retained = current.workouts.filter { !incomingAliases.contains($0.id) }
                candidate.workouts = Self.merged(candidate.workouts, retained).filter { !incomingAliases.contains($0.id) }
                // Restore complete merged rows when importing an older pre-merge backup.
                for joined in retained where !(joined.combinedIDs ?? []).isEmpty {
                    if let index = candidate.workouts.firstIndex(where: { $0.id == joined.id }),
                       candidate.workouts[index].combinedIDs == nil {
                        candidate.workouts[index] = joined
                    }
                }
                let activeAliases = Set(candidate.workouts.flatMap { $0.combinedIDs ?? [] })
                candidate.workouts.removeAll { currentAliases.contains($0.id) && activeAliases.contains($0.id) }''')
    return s.rstrip() + "\n" + STORE


def change_bridge(s):
    s = once(s, '        let recoveredEntry = journal.data.workouts.first(where: { $0.id == id })',
             '''        if journal.data.workouts.contains(where: { $0.combinedIDs?.contains(id) == true }) { return }
        let recoveredEntry = journal.data.workouts.first(where: { $0.id == id })''')
    marker = 'if journal.safeSnapshotData?.workouts.contains(where: { $0.id == id && !$0.notes.hasPrefix("Récupération V7.6.1 depuis Apple Santé") }) == true {'
    s = once(s, marker, '''if journal.safeSnapshotData?.workouts.contains(where: {
                    $0.combinedIDs?.contains(id) == true ||
                    ($0.id == id && !$0.notes.hasPrefix("Récupération V7.6.1 depuis Apple Santé"))
                }) == true {''')
    return s


def change_sport(body):
    body = once(body, '    @State private var showNew = false', '''    @State private var showNew = false
    @State private var showMerge = false''')
    body = once(body, '            .sheet(isPresented: $showNew)', '''            .sheet(isPresented: $showMerge) { BiluxMergeView() }
            .sheet(isPresented: $showNew)''')
    body = once(body, '                    V70ForgeSportEntry().environmentObject(journal)', '''                    Button { showMerge = true } label: {
                        Label("Fusionner deux séances", systemImage: "arrow.triangle.merge")
                            .frame(maxWidth: .infinity, minHeight: 40)
                    }.buttonStyle(.bordered).tint(Nuclear.gold)
                    DisclosureGroup("Programmes et progression") {
                        V70ForgeSportEntry().environmentObject(journal)
                    }.tint(Nuclear.gold)''')
    body = body.replace("NOUVELLE SÉANCE LIBRE", "AJOUTER UNE SÉANCE PASSÉE")
    body = body.replace("CRÉER UNE SÉANCE", "AJOUTER UNE SÉANCE PASSÉE")
    return body


def change_forge(s):
    s = once(s, '    @State private var draftID = UUID()', '''    @State private var draftID = UUID()
    @State private var withWatch = false
    @State private var overlappingLive = false
    @State private var pendingLive: WorkoutSession?''')
    s = once(s, 'prepared: prepared, restUntil: restUntil)', 'prepared: prepared, restUntil: restUntil, withWatch: withWatch)')
    s = once(s, '        !exerciseName.isEmpty || !prepared.isEmpty', '        withWatch || !exerciseName.isEmpty || !prepared.isEmpty')
    s = once(s, '                    draftID = item.id', '''                    draftID = item.id
                    withWatch = item.withWatch ?? false''')
    s = once(s, 'journal.safeSnapshotData?.workouts.contains { $0.id == id }', 'journal.safeSnapshotData?.workouts.contains { $0.represents(id) }')
    s = section(s, '                    Label("NUCLEAR FORGE"', '                if !v791Quick {', lambda _: '''                    if v791Quick && !saved {
                        Picker("Enregistrement", selection: $withWatch) {
                            Text("iPhone seul").tag(false)
                            Text("Avec la Watch").tag(true)
                        }.pickerStyle(.segmented)
                        if withWatch {
                            Text("Démarre Nuclear Live sur la Watch. Après le Live, associe tes séries à la séance reçue.")
                                .font(.caption).foregroundStyle(Nuclear.paleGold)
                        }
                    }
                }
''')
    s = once(s, '        .navigationTitle("La Forge")', '''        .navigationTitle(v791Quick ? "Ma séance" : "Séance programmée")
        .confirmationDialog("Un Live a été reçu pour cette heure. Même séance ?",
                            isPresented: $overlappingLive, titleVisibility: .visible) {
            Button("Associer mes séries au Live") {
                withWatch = true
                saveSession()
            }
            Button("Enregistrer séparément") { saveSession(allowSeparate: true) }
            Button("Annuler", role: .cancel) {}
        }
        .sheet(item: $pendingLive) { entry in
            BiluxMergeView(draft: entry) {
                draftClosed = true
                saved = true
                try? V792Draft.replace(lastDraftBytes, with: nil)
            }
        }''')
    s = once(s, 'Label("ENREGISTRER LA SÉANCE",', 'Label(withWatch ? "ASSOCIER AU LIVE" : "ENREGISTRER LA SÉANCE",')
    s = once(s, 'Button("RETOUR AU JOURNAL")', 'Button(v791Quick ? "RETOUR AU QG" : "RETOUR AU JOURNAL")')
    s = once(s, '    private func saveSession() {', '    private func saveSession(allowSeparate: Bool = false) {')
    a = s.index('        guard let minutes = Int(duration),')
    b = s.index('        var exercises = prepared', a)
    validate_duration = s[a:b]
    s = s[:a] + s[b:]
    marker = '        let xpBefore = journal.totalXP'
    s = once(s, marker, '''        if v791Quick && withWatch {
            guard keepDraft(), !alreadyLogged(draftID) else { return }
            pendingLive = WorkoutSession(id: draftID, date: sessionDate, activity: "Séries iPhone",
                                         durationMinutes: 0, notes: notes, rpe: rpe, exercises: exercises)
            return
        }
''' + validate_duration + '''        if v791Quick && !allowSeparate {
            let sessionEnd = sessionDate.addingTimeInterval(Double(minutes) * 60)
            if journal.data.workouts.contains(where: { live in
                let end = live.date.addingTimeInterval(Double(live.durationMinutes) * 60)
                return live.liveReport != nil && live.date < sessionEnd && end > sessionDate
            }) {
                overlappingLive = true
                return
            }
        }
''' + marker)
    s = once(s, 'DatePicker("Date", selection: $sessionDate, in: ...Date(), displayedComponents: .date)\n                    HStack {',
             'DatePicker("Date", selection: $sessionDate, in: ...Date(), displayedComponents: .date)\n                    if !withWatch { HStack {')
    s = once(s, '.frame(width: 64)\n                    }', '.frame(width: 64)\n                    } }')
    s = once(s, 'DisclosureGroup("Durée : \\(duration) min · Détails")', 'DisclosureGroup(withWatch ? "Date, effort et notes" : "Durée : \\(duration) min · Détails")')
    return s


def change_screen(s):
    if 'private struct V792Draft: Codable' not in s:
        s = update_screen(s)
    s = once(s, '    var restUntil: Date?\n\n    func encoded()', '    var restUntil: Date?\n    var withWatch: Bool? = nil\n\n    func encoded()')
    s = once(s, 'journal.safeSnapshotData?.workouts.contains { $0.id == item.id }', 'journal.safeSnapshotData?.workouts.contains { $0.represents(item.id) }')
    s = once(s, 'resumableWorkout == nil ? "Séance libre"', 'resumableWorkout == nil ? "Ma séance"')
    if 'heroPanel\n                    V791QGActions()\n                        .overlay(alignment: .bottomTrailing)' in s:
        s = once(s, '                    V791QGActions()\n', '')
        mark = '                    V70RebirthCommandDeck().environmentObject(journal)'
        s = once(s, mark, '                    V791QGActions()\n' + mark)
    s = once(s, '                    V70RebirthCommandDeck().environmentObject(journal)', '''                    V76TreatmentCard()
                    DisclosureGroup("Progression, programmes et sauvegardes") {
                        V70RebirthCommandDeck().environmentObject(journal)
                    }.tint(Nuclear.gold)''')
    s = section(s, 'private struct V70RebirthCommandDeck: View', 'private struct V70ForgeSportEntry: View',
        lambda body: section(once(body,'            V76TreatmentCard()\n',''),
            '                NavigationLink {\n                    V70NuclearForge()', '                NavigationLink {\n                    V70NuclearAnalytics()', lambda _: ''))
    s = section(s, 'private struct V70ForgeSportEntry: View', 'private struct V70DraftSet:',
        lambda body: section(body, '            Text("LA FORGE DU COMBATTANT', '            NavigationLink {\n                V70NuclearAnalytics()', lambda _: ''))
    s = section(s, 'struct SportScreen: View', 'struct NutritionScreen: View', change_sport)
    s = section(s, 'private struct V70NuclearForge: View', 'private struct V70NuclearAnalytics: View', change_forge)
    s = once(s, 'for item in workouts { byID[item.id] = item }', '''for item in workouts {
            byID[item.id] = item
            for key in item.combinedIDs ?? [] { byID[key] = item }
        }''')
    s = once(s, 'for session in journal.data.workouts { byID[session.id] = session }', '''for session in journal.data.workouts {
            byID[session.id] = session
            for key in session.combinedIDs ?? [] { byID[key] = session }
        }
        var uniqueSessions = Set<UUID>()''')
    s = once(s, '.compactMap { byID[$0.workoutID] }.sorted', '.compactMap { byID[$0.workoutID] }.filter { uniqueSessions.insert($0.id).inserted }.sorted')
    return s.rstrip() + "\n" + MERGE


def change_models(s):
    s = once(s, '    var liveReport: NuclearLiveReport? = nil', '''    var liveReport: NuclearLiveReport? = nil
    var combinedIDs: [UUID]? = nil''')
    s = once(s, 'struct BiluxData: Codable {', '''struct BiluxData: Codable {
    var lastSessionMerge: BiluxMergeBackup? = nil''')
    return s.rstrip() + "\n" + MODEL


LIVE81 = '\n// BILUX 8.1 · clé temporaire du Live, puis UUID définitif de Santé.\n@MainActor\nfinal class V81Session: ObservableObject {\n    static let shared = V81Session()\n    struct Status {\n        let key: UUID\n        let date: Date\n        let stamp: Double\n        let paused: Bool\n        let elapsed: Int\n        let sets: Int\n        let exercise: String?\n        let bpm: Double?\n        let kcal: Double?\n    }\n    @Published private(set) var current: Status?\n    @Published private(set) var revision = 0\n    private let defaults = UserDefaults.standard\n    private let closedKey = "bilux.81.closed"\n    private let activeKey = "bilux.81.active"\n    private var closed: [String] { defaults.stringArray(forKey: closedKey) ?? [] }\n\n    private init() {\n        if let message = defaults.dictionary(forKey: activeKey) { accept(message) }\n    }\n\n    func accept(_ message: [String: Any]) {\n        guard let raw = message["biluxSession"] as? String, let key = UUID(uuidString: raw),\n              !closed.contains(key.uuidString), let state = message["state"] as? String else { return }\n        if state == "cancelled" { close(key, cancelled: true); return }\n        guard state == "running" || state == "paused",\n              let origin = message["start"] as? Double, let stamp = message["timestamp"] as? Double,\n              let seconds = message["elapsed"] as? Int, let sets = message["sets"] as? Int,\n              origin.isFinite, stamp.isFinite, stamp >= origin,\n              (-120...18000).contains(Date().timeIntervalSince1970 - origin),\n              (0...18000).contains(seconds), (0...144).contains(sets) else { return }\n        let date = Date(timeIntervalSince1970: origin)\n        if let old = current {\n            guard old.key == key ? old.stamp < stamp : old.date < date else { return }\n        }\n        let changed = current?.key != key\n        current = Status(key: key, date: date, stamp: stamp, paused: state == "paused",\n                         elapsed: seconds, sets: sets, exercise: message["exercise"] as? String, bpm: message["bpm"] as? Double,\n                         kcal: message["kcal"] as? Double)\n        if changed || message["bpm"] == nil {\n            var cache = message\n            cache.removeValue(forKey: "bpm")\n            cache.removeValue(forKey: "kcal")\n            cache.removeValue(forKey: "exercise")\n            defaults.set(cache, forKey: activeKey)\n        }\n        if changed { revision += 1 }\n    }\n\n    func reply81(_ message: [String: Any]) -> [String: Any] {\n        guard let raw = message["biluxSession"] as? String, let key = UUID(uuidString: raw),\n              current?.key == key, let bytes = try? V792Draft.stored(),\n              let draft = try? JSONDecoder().decode(V792Draft.self, from: bytes),\n              draft.sessionKey == key else { return ["phoneSets": 0] }\n        return ["phoneSets": draft.prepared.reduce(0) { $0 + $1.sets.count },\n                "exercise": draft.prepared.last?.name ?? ""]\n    }\n\n    func expireIfNeeded() {\n        if let status = current, Date().timeIntervalSince(status.date) > 18000 {\n            current = nil\n            defaults.removeObject(forKey: activeKey)\n            revision += 1\n        }\n    }\n\n    func cancelled(_ key: UUID) -> Bool {\n        (defaults.stringArray(forKey: "bilux.81.cancelled") ?? []).contains(key.uuidString)\n    }\n\n    private func close(_ key: UUID, cancelled: Bool) {\n        if !closed.contains(key.uuidString) {\n            defaults.set(Array(([key.uuidString] + closed).prefix(100)), forKey: closedKey)\n        }\n        if cancelled {\n            let ids = defaults.stringArray(forKey: "bilux.81.cancelled") ?? []\n            defaults.set(Array(([key.uuidString] + ids).prefix(100)), forKey: "bilux.81.cancelled")\n        }\n        if current?.key == key {\n            current = nil\n            defaults.removeObject(forKey: activeKey)\n        }\n        revision += 1\n    }\n\n    // Only the Watch writes a paired workout. Fold validated phone exercises into\n    // the incoming record BEFORE the journal write. Never guess by date or name.\n    func includePhone(_ entry: inout WorkoutSession, message: [String: Any], journal: BiluxStore) {\n        guard let raw = message["biluxSession"] as? String, let key = UUID(uuidString: raw),\n              key != entry.id, let snapshot = journal.safeSnapshotData,\n              !snapshot.workouts.contains(where: { $0.id != entry.id && $0.represents(key) }) else { return }\n        if !entry.represents(key) { entry.combinedIDs = (entry.combinedIDs ?? []) + [key] }\n        guard let bytes = try? V792Draft.stored(),\n              let draft = try? JSONDecoder().decode(V792Draft.self, from: bytes),\n              draft.sessionKey == key, draft.id != key, draft.id != entry.id,\n              !snapshot.workouts.contains(where: { $0.represents(draft.id) }),\n              draft.noPendingInput,\n              entry.exercises.count + draft.prepared.count <= 25 else { return }\n        let addition = WorkoutSession(id: draft.id, date: draft.date, activity: entry.activity,\n                                      durationMinutes: 0, notes: draft.notes, rpe: draft.effort,\n                                      exercises: draft.prepared)\n        if draft.prepared.isEmpty && draft.notes.isEmpty && draft.effort == 6 {\n            entry.combinedIDs = (entry.combinedIDs ?? []) + [draft.id]\n        } else {\n            entry = BiluxSessionPair(entry, addition, fromDraft: true).combined(.both)\n        }\n    }\n\n    func committed(_ message: [String: Any], journal: BiluxStore, id: UUID) {\n        guard let raw = message["biluxSession"] as? String, let key = UUID(uuidString: raw),\n              let row = journal.safeSnapshotData?.workouts.first(where: { $0.represents(id) }) else { return }\n        if let bytes = try? V792Draft.stored(),\n           let draft = try? JSONDecoder().decode(V792Draft.self, from: bytes),\n           draft.sessionKey == key, row.represents(draft.id) {\n            if let launch = draft.program, !draft.prepared.isEmpty { try? V73LedgerStore.link(launch, to: row) }\n            try? V792Draft.replace(bytes, with: nil)\n        }\n        close(key, cancelled: false)\n    }\n}\n\nprivate extension V792Draft {\n    var noPendingInput: Bool {\n        exerciseName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty &&\n        sets.count == 1 && sets[0].reps == V70DraftSet().reps && sets[0].weight == V70DraftSet().weight\n    }\n}\n'
PANEL81 = '    private var finishedRow: WorkoutSession? {\n        guard let key = sessionKey else { return nil }\n        return journal.safeSnapshotData?.workouts.first { $0.represents(key) }\n    }\n\n    private func join(_ status: V81Session.Status) {\n        guard !saved, draftLoaded, sessionKey == nil, !draftClosed else { return }\n        sessionKey = status.key\n        sessionDate = status.date\n        withWatch = true\n        keepDraft()\n    }\n\n    private func sync81() {\n        link81.expireIfNeeded()\n        guard draftLoaded, !draftClosed, !saved else { return }\n        if alreadyLogged(draftID) {\n            draftClosed = true\n            saved = true\n            return\n        }\n        if let key = sessionKey, link81.cancelled(key) {\n            sessionKey = nil\n            withWatch = false\n            keepDraft()\n            errorText = "Séance annulée sur la Watch. Les saisies iPhone restent en brouillon."\n            return\n        }\n        if let current = link81.current, sessionKey == nil, !restoredUnlinked {\n            join(current)\n        }\n        if finishedRow != nil && currentDraft.noPendingInput && prepared.isEmpty && notes.isEmpty {\n            draftClosed = true\n            saved = true\n            try? V792Draft.replace(lastDraftBytes, with: nil)\n        }\n    }\n\n    @ViewBuilder private var sessionBanner: some View {\n        if let active = link81.current, sessionKey == active.key {\n            VStack(alignment: .leading, spacing: 5) {\n                Label(active.paused ? "En pause" : "Séance en cours", systemImage: "applewatch")\n                    .font(.headline).foregroundStyle(Nuclear.gold)\n                TimelineView(.periodic(from: .now, by: 1)) { context in\n                    let gap = max(0, context.date.timeIntervalSince1970 - active.stamp)\n                    let time = active.elapsed + (active.paused || gap > 30 ? 0 : Int(gap))\n                    HStack {\n                        Text(String(format: "%02d:%02d", time / 60, time % 60))\n                        if gap < 30, let rate = active.bpm, (35...240).contains(rate) {\n                            Text("\\(Int(rate.rounded())) bpm")\n                        }\n                        if let energy = active.kcal, (0...50000).contains(energy) {\n                            Text("\\(Int(energy.rounded())) kcal")\n                        }\n                    }.font(.headline.monospacedDigit())\n                    if gap > 30 { Text("Dernier relevé reçu · en attente de la Watch").font(.caption2) }\n                }\n                Text("\\(active.sets) séries Watch · \\(prepared.reduce(0) { $0 + $1.sets.count }) séries iPhone")\n                    .font(.caption.monospacedDigit())\n                if let name = active.exercise {\n                    Text("Sur la montre · " + name).font(.caption2).foregroundStyle(Nuclear.paleGold)\n                }\n                Text("Valide chaque exercice ici. Termine sur la Watch.").font(.caption)\n            }\n        } else if finishedRow != nil {\n            Label("Séance reçue · complète la saisie", systemImage: "checkmark.circle").foregroundStyle(Nuclear.gold)\n        } else if sessionKey != nil {\n            Text("Séries conservées. En attente de la synchronisation Watch.").font(.caption)\n        } else if let active = link81.current {\n            Button("Joindre ce brouillon à la séance en cours") { join(active) }\n                .buttonStyle(.borderedProminent).tint(Nuclear.gold)\n        } else if withWatch {\n            Text("En attente de la Watch · tes séries restent ici.").font(.caption)\n            Button("Je n’ai pas lancé la Watch") { withWatch = false; keepDraft() }.font(.caption)\n        } else {\n            Text("Tu peux lancer la séance sur ta Watch pour ajouter le suivi en direct.").font(.caption)\n        }\n    }\n\n    @ViewBuilder private var endAction81: some View {\n        if sessionKey != nil && finishedRow == nil {\n            Text("La Watch enregistre la séance complète.").font(.caption).foregroundStyle(Nuclear.paleGold)\n            if link81.current == nil || Date().timeIntervalSince1970 - (link81.current?.stamp ?? 0) > 90 {\n                Button("Retrouver une séance déjà reçue") { saveSession(findRecorded: true) }.font(.caption)\n            }\n        } else if sessionKey == nil && link81.current != nil {\n            Text("Un autre brouillon est ouvert. Aucun enregistrement séparé pendant le Live.").font(.caption)\n        } else {\n            Button {\n                if finishedRow != nil || withWatch { saveSession() }\n                else { endPhonePrompt = true }\n            } label: {\n                Label(finishedRow != nil ? "Compléter la séance" : (withWatch ? "Retrouver ma séance" : "Terminer"),\n                      systemImage: "checkmark.circle.fill").frame(maxWidth: .infinity, minHeight: 44)\n            }.buttonStyle(.borderedProminent).tint(Nuclear.gold)\n            .confirmationDialog("Aucune Watch détectée", isPresented: $endPhonePrompt, titleVisibility: .visible) {\n                Button("Enregistrer sur iPhone seul") { saveSession() }\n                Button("J’ai démarré sur la Watch") {\n                    withWatch = true\n                    restoredUnlinked = false\n                    keepDraft()\n                    sync81()\n                }\n                Button("Continuer", role: .cancel) {}\n            }\n        }\n    }\n'

def block81(s, name, fn):
    a = s.index('private struct ' + name + ': View {')
    b = s.index('\n}', a) + 2
    return s[:a] + fn(s[a:b]) + s[b:]


def editor81(s):
    fields = s[s.index('    @AppStorage("bilux.v76.rest.seconds")'):s.index('    private func startFree(')]
    fields = fields.replace('    @State private var cancelConfirm = false\n', '')
    editor = s[s.index('        if draft.isFree { selector(draft) }'):s.index('        if live.phase == .running || live.phase == .paused {')]
    editor = once(editor, '                Text("EXERCICE ', '                if !draft.isFree { Text("EXERCICE ')
    editor = once(editor, '                Text(target.name).font(.headline)', '                Text(target.name).font(.headline) }')
    return '''private struct V81SeriesEditor: View {
    @EnvironmentObject private var bridge: WatchBridge
    @ObservedObject var live: V61NuclearLive
    let draft: V76ForgeDraft
    init(live: V61NuclearLive, draft: V76ForgeDraft) {
        self.live = live
        self.draft = draft
    }
    private enum CrownField: Hashable { case weight, reps }
    @FocusState private var crownField: CrownField?
''' + fields + r'''
    var body: some View {
        if let until = draft.restUntil {
            TimelineView(.periodic(from: .now, by: 1)) { tick in
                Text("Repos · \(max(0, Int(ceil(until.timeIntervalSince(tick.date))))) s")
                    .font(.caption.bold()).foregroundStyle(V54ReactorTheme.gold)
            }
        }
''' + editor + '''    }
}'''


def view81(s):
    settings = s[s.rindex('                    V54ReactorCard', 0, s.index('Stepper(value: $maxReferenceBPM')):s.index('                } else {\n                    V54ReactorCard(accent: V54ReactorTheme.gold)')]
    active = s[s.index('                    V54ReactorCard(accent: V54ReactorTheme.gold)'):s.index('                Text("Une séance HealthKit terminée')]
    active = section(active, '                    V54ReactorCard(accent: V54ReactorTheme.purple)', '                    if live.phase == .paused', lambda _: r'''                    if let zone = live.cardiacZone {
                        Text("Zone Z\(zone) · réf. \(live.maxReferenceBPM) bpm").font(.caption2)
                    }
                    if let draft = live.forgeDraft, live.phase == .running || live.phase == .paused {
                        V81SeriesEditor(live: live, draft: draft)
                    }
''')
    active = once(active, 'Button { live.finish() } label:', 'Button { confirmEnd = true } label:')
    active = once(active, '                        Button(role: .destructive)', '''                        .confirmationDialog("Terminer et enregistrer cette séance ?", isPresented: $confirmEnd, titleVisibility: .visible) {
                            Button("Enregistrer") { live.finish() }
                            Button("Continuer", role: .cancel) {}
                        }
                        Button(role: .destructive)''')
    top = s[:s.index('    var body: some View')]
    top = once(top, '    @State private var showV78Forge = false', '''    @State private var confirmEnd = false
    @State private var choosingMode = false
    @State private var options = false
    @State private var chosen: V76PlanDay?
    @AppStorage("bilux.v76.rest.seconds") private var restSeconds = 90''')
    return top + r'''    private var setup: some View {
        VStack(alignment: .leading, spacing: 7) {
            if manualStart > 0 {
                Button("Reprendre le chrono existant") { manualEntry = true }
            } else {
                Button {
                    let mode = selectedMode
                    let plan = chosen
                    choosingMode = false
                    options = false
                    Task {
                        await live.start(mode: mode, bridge: bridge, referenceMaxBPM: maxReferenceBPM,
                                         enableHaptics: zoneHaptics, forgeDay: plan)
                        if live.inProgress { chosen = nil }
                    }
                } label: {
                    Label("Démarrer", systemImage: "play.fill").font(.headline)
                }.buttonStyle(.borderedProminent).tint(V54ReactorTheme.gold)
                Button { choosingMode.toggle() } label: {
                    Label(chosen?.title ?? (selectedMode == .strength ? "Musculation libre" : selectedMode.rawValue),
                          systemImage: choosingMode ? "chevron.up" : "chevron.down").font(.caption.bold())
                }
                if choosingMode {
                    ForEach(V61LiveMode.allCases) { mode in
                        Button(mode.rawValue) { selectedMode = mode; chosen = nil; choosingMode = false }
                    }
                    if let model = bridge.snapshot.v78Model, !model.isEmpty {
                        Button("Derniers exercices") {
                            selectedMode = .strength; chosen = V78Reactor.day(model); choosingMode = false
                        }
                    }
                    ForEach(bridge.snapshot.forgeDays ?? []) { day in
                        Button(day.planName + " · " + day.title) {
                            selectedMode = .strength; chosen = day; choosingMode = false
                        }
                    }
                    Button("Actualiser") { bridge.refresh() }
                }
                if let result = live.v78Result {
                    Text(result).font(.caption2)
                    if let report = bridge.snapshot.v78Debrief, report.id == live.v78FinishedID {
                        Text("\(report.xp) XP · Records : " + (report.records.isEmpty ? "aucun" : report.records.joined(separator: ", "))).font(.caption2)
                    }
                }
                Button("Réglages") { options.toggle() }.font(.caption2)
                if options {
                    Stepper(value: $restSeconds, in: 30...300, step: 15) { Text("Repos : \(restSeconds) s").font(.caption2) }
''' + settings + '''                }
            }
        }
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 7) {
                V54ReactorTitle(text: "MA SÉANCE", symbol: "heart.fill")
                    .sheet(isPresented: $manualEntry) { V54WatchWorkoutView().environmentObject(bridge).disabled(live.inProgress) }
                if !live.inProgress {
                    setup
                } else {
''' + active + '''            }.padding(.horizontal, 5).padding(.bottom, 8)
        }
        .onAppear { bridge.refresh() }
        .onChange(of: manualStart) { value in if value <= 0 { manualEntry = false } }
        .containerBackground(.clear, for: .tabView)
    }
}'''


def watch81(s):
    s = block81(s, 'V76WatchForge', editor81)
    s = block81(s, 'V61LiveWorkoutView', view81)
    s = section(s, '    func openSeriesForCurrentLive()', '    func selectFreeExercise', lambda _: '''    private var v81Key = UUID()
    private var lastSignal = Date.distantPast
    private func signal81(_ status: String, durable: Bool = false) {
        guard let begunAt else { return }
        lastSignal = Date()
        bridge?.publish81(id: v81Key, start: begunAt, state: status, elapsed: elapsed(),
                          bpm: bpm, kcal: activeKcal, sets: forgeDraft?.count ?? 0, durable: durable)
    }

''')
    s = once(s, '        if let day = forgeDay { forgeDraft = V76ForgeDraft(day: day) } else { forgeDraft = nil }', '''        v81Key = UUID()
        v78Result = nil
        v78FinishedID = nil
        forgeDraft = V76ForgeDraft(day: forgeDay ?? V78Reactor.day([]))''')
    s = once(s, '                        self.phase = .running\n                        self.message = nil', '''                        self.phase = .running
                        self.message = nil
                        self.signal81("running", durable: true)''')
    s = once(s, '        forgeDraft = draft\n', '        forgeDraft = draft\n        signal81("running")\n')
    s = once(s, '            phase = .paused\n', '            phase = .paused\n            signal81("paused", durable: true)\n')
    s = once(s, '            session?.resume()\n            phase = .running', '            session?.resume()\n            phase = .running\n            signal81("running", durable: true)')
    s = once(s, '        guard let builder else { return }\n        if heartUpdated,', '''        guard let builder else { return }
        defer {
            if phase == .running, Date().timeIntervalSince(lastSignal) >= 8 { signal81("running") }
        }
        if heartUpdated,''')
    s = once(s, '        if let draft = forgeDraft, !(draft.isFree && draft.count == 0), !draft.payload.valid {',
             '        if let draft = forgeDraft, draft.count > 0, !draft.payload.valid {')
    s = once(s, 'Valide au moins une série réellement effectuée dans Forge Live.', 'Vérifie les séries avant de terminer.')
    s = once(s, '                        sampleCount: self.heartSamples, forgePayload:', '                        sampleCount: self.heartSamples, sessionKey: self.v81Key, forgePayload:')
    s = once(s, '        guard inProgress, phase != .finishing else { return }', '''        guard inProgress, phase != .finishing else { return }
        signal81("cancelled", durable: true)''')
    s = once(s, '    private func fail(_ text: String) {', '''    private func fail(_ text: String) {
        signal81("cancelled", durable: true)''')
    s = s.replace('Une vraie séance HealthKit distincte de la Forge manuelle.', 'Un seul entraînement HealthKit avec ses séries.')
    if 'V76WatchForge(' in s or 'showV78Forge' in s or s.count('await live.start(') != 1:
        raise ValueError("Plusieurs démarrages Watch détectés")
    s = once(s, '        v81Key = UUID()', '        v81Key = UUID()\n        bridge.resetPhone81(v81Key)')
    s = once(s, '                          bpm: bpm, kcal: activeKcal, sets: forgeDraft?.count ?? 0, durable: durable)', '''                          bpm: bpm, kcal: activeKcal, sets: forgeDraft?.count ?? 0,
                          last: forgeDraft?.actual.last?.name, durable: durable)''')
    s = once(s, '                        V81SeriesEditor(live: live, draft: draft)', '''                        if !bridge.phoneSummary81.isEmpty {
                            Label(bridge.phoneSummary81, systemImage: "iphone").font(.caption2)
                                .foregroundStyle(V54ReactorTheme.paleGold)
                        }
                        V81SeriesEditor(live: live, draft: draft)''')
    s = once(s, 'V54WatchWorkoutView().environmentObject(bridge).disabled(live.inProgress)', 'V54WatchWorkoutView().environmentObject(bridge).disabled(live.inProgress || manualStart <= 0)')
    return s


def watchbridge81(s):
    s = once(s, 'sampleCount: Int, forgePayload: V76ForgePayload? = nil)', 'sampleCount: Int, sessionKey: UUID, forgePayload: V76ForgePayload? = nil)')
    s = once(s, '        event["sampleCount"] = sampleCount', '''        event["sampleCount"] = sampleCount
        event["biluxSession"] = sessionKey.uuidString''')
    return once(s, '    func finishLiveWorkout(', '''    @Published private(set) var phoneSummary81 = ""
    private var phoneKey81: UUID?
    private var phoneStamp81: Double = 0

    func resetPhone81(_ key: UUID) {
        phoneKey81 = key
        phoneSummary81 = ""
        phoneStamp81 = 0
    }

    func publish81(id: UUID, start: Date, state: String, elapsed: Int,
                   bpm: Double?, kcal: Double?, sets: Int, last: String?, durable: Bool) {
        guard WCSession.isSupported() else { return }
        let wc = WCSession.default
        guard wc.activationState == .activated else { return }
        var packet: [String: Any] = ["type": "bilux81", "biluxSession": id.uuidString,
            "start": start.timeIntervalSince1970, "timestamp": Date().timeIntervalSince1970,
            "state": state, "elapsed": elapsed, "sets": sets]
        if durable { wc.transferUserInfo(packet) }
        if wc.isReachable {
            if let bpm { packet["bpm"] = bpm }
            if let kcal { packet["kcal"] = kcal }
            if let last { packet["exercise"] = last }
            let sent = Date().timeIntervalSince1970
            wc.sendMessage(packet, replyHandler: { [weak self] reply in
                guard let count = reply["phoneSets"] as? Int, (0...300).contains(count) else { return }
                let exercise = String((reply["exercise"] as? String ?? "").prefix(80))
                Task { @MainActor in
                    guard let self, self.phoneKey81 == id, self.phoneStamp81 <= sent else { return }
                    self.phoneStamp81 = sent
                    self.phoneSummary81 = count == 0 ? "" : "\\(count) séries · \\(exercise)"
                }
            }, errorHandler: { _ in })
        }
    }

    func finishLiveWorkout(''')


def phonebridge81(s):
    s = once(s, '        guard message["type"] as? String == "v76Treatment" else { return false }', '''        if message["type"] as? String == "bilux81" {
            V81Session.shared.accept(message)
            return true
        }
        guard message["type"] as? String == "v76Treatment" else { return false }''')
    s = once(s, '            let handled = receiveV76Event(message)', '''            if message["type"] as? String == "bilux81" {
                V81Session.shared.accept(message)
                replyHandler(V81Session.shared.reply81(message))
                return
            }
            let handled = receiveV76Event(message)''')
    s = once(s, '                    UserDefaults.standard.set(id.uuidString, forKey: "bilux.v79.lastReceivedWorkout")', '''                    V81Session.shared.committed(message, journal: journal, id: id)
                    UserDefaults.standard.set(id.uuidString, forKey: "bilux.v79.lastReceivedWorkout")''')
    s = once(s, '''            journal.updateWorkout(entry)
        } else { journal.add(entry) }''', '''        }
        if isLive { V81Session.shared.includePhone(&entry, message: message, journal: journal) }
        if recoveredEntry != nil { journal.updateWorkout(entry) }
        else { journal.add(entry) }''')
    s = once(s, '        if let forge, isLive, journal.safeSnapshotData?.workouts.contains(where: { $0.id == entry.id }) == true {',
             '        if isLive, journal.safeSnapshotData?.workouts.contains(where: { $0.id == entry.id }) == true {')
    s = once(s, '            V76LinkWatchWorkout(forge, workout: entry)', '            if let forge { V76LinkWatchWorkout(forge, workout: entry) }')
    return s


def store81(s):
    return once(s, '        updated.combinedIDs = data.workouts[index].combinedIDs', '''        let previous81 = data.workouts[index].combinedIDs ?? []
        if !previous81.isEmpty {
            updated.combinedIDs = Array(Set(previous81 + (session.combinedIDs ?? [])))
                .sorted { $0.uuidString < $1.uuidString }
        }''')


def form81(s):
    s = once(s, '    var v791Quick = false', '''    var v791Quick = true
    @ObservedObject private var link81 = V81Session.shared
    @State private var sessionKey: UUID?
    @State private var restoredUnlinked = false
    @State private var endPhonePrompt = false
    @State private var program81: V73ForgeLaunch?
    @State private var showTargets = false

    init(launch: V73ForgeLaunch? = nil, v791Quick: Bool = true) {
        self.launch = launch
        self.v791Quick = v791Quick
    }''')
    s = section(s, '                VStack(alignment: .leading, spacing: 5) {\n                    if v791Quick && !saved', '                if !prepared.isEmpty {', lambda _: r'''                if !saved {
                    sessionBanner
                    if let program81 {
                        DisclosureGroup(program81.day.title, isExpanded: $showTargets) {
                            ForEach(program81.day.exercises) { target in
                                Button("\(target.name) · \(target.sets) × \(target.reps)") {
                                    exerciseName = target.name
                                    draftSets = [V70DraftSet(reps: String(target.reps), weight: String(target.weight))]
                                }.disabled(!currentDraft.noPendingInput)
                            }
                        }.tint(Nuclear.gold)
                    }
                    DisclosureGroup(withWatch ? "Effort et notes" : "Durée : \(duration) min · Détails") { v79SessionSettings }
                }
''')
    s = section(s, '                        Button {\n                            saveSession()', '                        if v791Quick && (lastDraftBytes', lambda _: '                        endAction81\n')
    s = once(s, '                        Text("Une seule séance est ajoutée au journal. XP et quêtes restent calculés par BILUX.")\n                            .font(.caption2).foregroundStyle(Nuclear.muted)\n','')
    s = once(s, '        .navigationTitle(v791Quick ? "Ma séance" : "Séance programmée")','        .navigationTitle("Ma séance")')
    s = once(s, '            Button("Enregistrer séparément") { saveSession(allowSeparate: true) }\n','')
    s = once(s, '        .onAppear(perform: prefillFromProgram)\n        .onAppear(perform: openDraft)', '''        .onAppear { openDraft(); sync81() }
        .onChange(of: link81.revision) { _ in sync81() }''')
    s = once(s, '            if phase != .active { keepDraft() }', '            if phase != .active { keepDraft() } else { sync81() }')
    s = once(s, '    private var currentDraft: V792Draft {', PANEL81 + '\n    private var currentDraft: V792Draft {')
    s = once(s, 'prepared: prepared, restUntil: restUntil, withWatch: withWatch)', '''prepared: prepared, restUntil: restUntil, withWatch: withWatch,
                  sessionKey: sessionKey, program: program81)''')
    s = once(s, '        withWatch || !exerciseName.isEmpty', '        program81 != nil || withWatch || !exerciseName.isEmpty')
    s = once(s, '                    withWatch = item.withWatch ?? false', '''                    withWatch = item.withWatch ?? false
                    sessionKey = item.sessionKey
                    program81 = item.program
                    restoredUnlinked = item.sessionKey == nil''')
    s = once(s, '            openingDate = sessionDate', '''            if lastDraftBytes == nil, let launch {
                program81 = launch
                showTargets = true
                duration = String(launch.day.durationMinutes)
            }
            openingDate = sessionDate''')
    s = section(s, '    private func prefillFromProgram()', '    private var v79SessionSettings', lambda _: '')
    s = once(s, '                    DatePicker("Date", selection: $sessionDate, in: ...Date(), displayedComponents: .date)', '                    if sessionKey == nil { DatePicker("Date", selection: $sessionDate, in: ...Date(), displayedComponents: .date) }')
    s = once(s, '        restUntil = nil\n    }\n\n    private func saveSession(allowSeparate: Bool = false) {', '''        restUntil = nil
        keepDraft()
    }

    private func saveSession(findRecorded: Bool = false) {
        let launch = program81
        if sessionKey == nil && link81.current != nil { sync81(); return }
        if alreadyLogged(draftID) { saved = true; draftClosed = true; return }''')
    s = once(s, '        if v791Quick && withWatch {', '''        if let record = finishedRow {
            guard keepDraft() else { return }
            let extra = WorkoutSession(id: draftID, date: sessionDate, activity: record.activity,
                                       durationMinutes: 0, notes: notes, rpe: rpe, exercises: exercises)
            do {
                try journal.combineSessions(BiluxSessionPair(record, extra, fromDraft: true), choice: .both)
                if let launch { try? V73LedgerStore.link(launch, to: record) }
                draftClosed = true
                saved = true
                try? V792Draft.replace(lastDraftBytes, with: nil)
            } catch {
                errorText = "Impossible de compléter la séance. Vérifie la limite de 25 exercices. Tes saisies restent ici."
            }
            return
        }
        if sessionKey != nil && !findRecorded { keepDraft(); return }
        if withWatch || sessionKey != nil {''')
    s = once(s, '        if v791Quick && !allowSeparate {','        if v791Quick {')
    s = s.replace('Exercices préparés','Exercices validés').replace('Abandonner le brouillon', 'Effacer les saisies iPhone')
    s = s.replace('Abandonner cette séance libre ?', 'Effacer les saisies iPhone ? La Watch continue si elle est active.')
    return s


def screen81(s):
    s = once(s, '    var withWatch: Bool? = nil', '''    var withWatch: Bool? = nil
    var sessionKey: UUID? = nil
    var program: V73ForgeLaunch? = nil''')
    s = once(s, 'private struct V73ForgeLaunch {','private struct V73ForgeLaunch: Codable {')
    s = block81(s, 'V70NuclearForge', form81)
    s = once(s, 'private struct V791QGActions: View {', '''private struct V791QGActions: View {
    @ObservedObject private var link81 = V81Session.shared''')
    s = once(s, 'Label(resumableWorkout == nil ? "Ma séance" : "Reprendre ma séance",', 'Label(link81.current != nil ? "Séance en cours" : (resumableWorkout == nil ? "Ma séance" : "Reprendre ma séance"),')
    s = once(s, 'struct SportScreen: View {', '''struct SportScreen: View {
    @ObservedObject private var link81 = V81Session.shared''')
    # Scope the alternate history action to SportScreen, including older multiline button labels.
    start = s.index('struct SportScreen: View {')
    stop = s.index('struct NutritionScreen: View', start)
    sport = s[start:stop]
    import re
    # Some earlier releases split the label across multiple lines.
    match = re.search(r'(?m)^([ ]*)Button\s*\{\s*showNew\s*=\s*true\s*\}\s*label:\s*\{', sport)
    if not match:
        raise ValueError('Bouton du journal introuvable')
    sport = once(sport, match.group(), '''                    if link81.current != nil {
                        NavigationLink { V70NuclearForge(v791Quick: true) } label: {
                            Label("Séance en cours", systemImage: "applewatch")
                        }.buttonStyle(.borderedProminent).tint(Nuclear.gold)
                    } else {
                    Button { showNew = true } label: {''')
    sport = once(sport, '                    Button { showMerge = true } label:', '                    }\n                    Button { showMerge = true } label:')
    s = s[:start] + sport + s[stop:]
    for old,new in [('DÉMARRER DANS LA FORGE','OUVRIR MA SÉANCE'), ('ETERNAL FORGE · V7.3','MES PROGRAMMES'),
                    ('"Eternal Forge"', '"Mes programmes"'), ('REVENIR À LA FORGE', 'REVENIR À MA SÉANCE'),
                    ('Tes journées de Forge', 'Journées du programme'), ('dans la Forge','dans Ma séance'),
                    ("La Forge permet d'enregistrer tes séries.", "Tes séries apparaîtront ici.")]:
        s = s.replace(old, new)
    return s.rstrip() + '\n' + LIVE81


def main():
    cli = ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    group.add_argument("--commit", action="store_true", help="Appliquer et créer un commit local limité aux fichiers modifiés")
    group.add_argument("--check", action="store_true", help="Vérifier sans modifier le projet")
    args = cli.parse_args()
    transforms = {
        'BiluxIOS/BiluxScreens.swift': change_screen,
        'BiluxIOS/BiluxStore.swift': change_store,
        'BiluxIOS/Models.swift': change_models,
        'BiluxIOS/WatchPhoneBridge.swift': change_bridge,
        'BiluxWatch/WatchRootView.swift': change_watch,
    }
    changes = {}
    if not Path('BiluxIOS/BiluxScreens.swift').is_file():
        cli.exit(1, 'Ouvre le dossier qui contient codemagic.yaml.\n')
    markers = ('struct BiluxMergeView:', 'func combineSessions(', 'struct BiluxSessionPair',
               '$0.combinedIDs?.contains(id)', 'func openSeriesForCurrentLive()')
    next_stage = [screen81, store81, lambda s: s, phonebridge81, watch81, watchbridge81]
    paths = list(transforms) + ['BiluxWatch/WatchBridge.swift']
    for path in paths:
        if not Path(path).is_file():
            cli.exit(1, f"Source absente : {path}. Aucun changement.\n")
    installed = ('final class V81Session:', 'let previous81 =', 'var combinedIDs:', 'V81Session.shared.includePhone(',
                 'struct V81SeriesEditor:', 'func publish81(')
    checked = [marker in Path(path).read_text() for path,marker in zip(paths,installed)]
    if all(checked):
        print('BILUX 8.1 est déjà installé.')
        return
    if any(checked[:2]+checked[3:]):
        cli.exit(1, 'Installation 8.1 incomplète. Aucun changement.\n')
    present = [marker in Path(path).read_text() for path, marker in zip(transforms, markers)]
    if any(present) and not all(present):
        cli.exit(1, 'Installation 8.0 incomplète. Aucun changement.\n')
    for name, transform in zip(paths, next_stage):
        path = Path(name)
        raw = path.read_text()
        try:
            base = raw if all(present) or name not in transforms else transforms[name](raw)
            changes[path] = raw, transform(base)
        except (ValueError, SystemExit) as exc:
            cli.exit(1, f"Source incompatible dans {name} ({exc}). Aucun changement.\n")
    versions = set()
    for target in ("BiluxIOS", "BiluxWatch", "BiluxWatchWidget"):
        path = Path(target) / "Info.plist"
        raw = path.read_text()
        build = int(plistlib.loads(raw.encode())["CFBundleVersion"])
        versions.add(build)
        pattern = r"(<key>CFBundleVersion</key>\s*<(?:string|integer)>)" + str(build) + r"(?=</)"
        updated, count = re.subn(pattern, lambda m: m[1] + str(build + 1), raw)
        if count != 1:
            cli.exit(1, f"Numéro de build illisible dans {path}.\n")
        changes[path] = raw, updated
    if len(versions) != 1:
        cli.exit(1, "Les numéros de build iPhone, Watch et widget diffèrent.\n")
    project = Path("BiluxIOS.xcodeproj/project.pbxproj")
    raw = project.read_text()
    found = set(re.findall(r"CURRENT_PROJECT_VERSION = (\d+);", raw))
    if found and found != {str(build)}:
        cli.exit(1, "Numéros de build Xcode et Info.plist différents.\n")
    changes[project] = raw, raw.replace(f"CURRENT_PROJECT_VERSION = {build};",
                                        f"CURRENT_PROJECT_VERSION = {build + 1};")
    touched = [str(path) for path,(old,new) in changes.items() if old != new]
    if args.commit:
        dirty = subprocess.check_output(["git", "status", "--porcelain", "--", *touched])
        if dirty.strip():
            cli.exit(1, "Modifications locales sur des fichiers concernés. Aucune modification appliquée.\n" + dirty.decode(errors="replace"))
        subprocess.run(["git","ls-files","--error-unmatch","--",*touched], check=True, stdout=subprocess.DEVNULL)
    diff = "".join("".join(difflib.unified_diff(a.splitlines(True), b.splitlines(True),
                                                "a/" + str(path), "b/" + str(path)))
                   for path, (a, b) in changes.items()).encode()
    subprocess.run(["git", "apply", "--check", "-"], input=diff, check=True)
    if not args.check:
        subprocess.run(["git", "apply", "-"], input=diff, check=True)
    if args.commit:
        subprocess.run(["git", "commit", "--only", "-m", "BILUX 8.1 - Séance unique iPhone et Watch",
                        "--", *touched], check=True)
    print(f"BILUX 8.1 · build {build + 1} · " + ("vérifié" if args.check else "appliqué"))


if __name__ == "__main__":
    main()
