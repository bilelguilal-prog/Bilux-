"""BILUX V8.0 · séance Live et fusion · pour V7.9.1 et V7.9.2."""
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


def main():
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("--check", action="store_true", help="Vérifier sans modifier le projet")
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
    present = [marker in Path(path).read_text() for path, marker in zip(transforms, markers)]
    if all(present):
        print('BILUX 8.0 est déjà installé.')
        return
    if any(present):
        cli.exit(1, 'Installation incomplète détectée. Vérifie les fichiers déjà modifiés.\n')
    for name, transform in transforms.items():
        path = Path(name)
        raw = path.read_text()
        try:
            changes[path] = raw, transform(raw)
        except (ValueError, SystemExit) as exc:
            cli.exit(1, f"Source incompatible dans {name} ({exc}). Version QG 7.9.1 ou 7.9.2 requise.\n")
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
    diff = "".join("".join(difflib.unified_diff(a.splitlines(True), b.splitlines(True),
                                                "a/" + str(path), "b/" + str(path)))
                   for path, (a, b) in changes.items()).encode()
    subprocess.run(["git", "apply", "--check", "-"], input=diff, check=True)
    if not args.check:
        subprocess.run(["git", "apply", "-"], input=diff, check=True)
    print(f"BILUX 8.0 · build {build + 1} · " + ("vérifié" if args.check else "appliqué"))


if __name__ == "__main__":
    main()
