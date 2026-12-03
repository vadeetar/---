CREATE TABLE IF NOT EXISTS vacancies (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL CHECK(length(title) BETWEEN 1 AND 120),
    skills TEXT NOT NULL CHECK(length(skills) > 0)
);
CREATE TABLE IF NOT EXISTS candidates (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL CHECK(length(name) BETWEEN 1 AND 120),
    email TEXT NOT NULL UNIQUE,
    skills TEXT NOT NULL CHECK(length(skills) > 0)
);
CREATE TABLE IF NOT EXISTS applications (
    id INTEGER PRIMARY KEY,
    vacancy INTEGER NOT NULL REFERENCES vacancies(id),
    candidate INTEGER NOT NULL REFERENCES candidates(id),
    stage TEXT NOT NULL DEFAULT 'new'
        CHECK(stage IN ('new','screen','interview','offer','hired','rejected')),
    UNIQUE(vacancy, candidate)
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY,
    application INTEGER NOT NULL REFERENCES applications(id),
    stage TEXT NOT NULL CHECK(stage IN ('new','screen','interview','offer','hired','rejected')),
    changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS history_application ON history(application, id);
CREATE INDEX IF NOT EXISTS applications_candidate ON applications(candidate);
CREATE TABLE IF NOT EXISTS settings (key TEXT NOT NULL PRIMARY KEY);
CREATE TABLE IF NOT EXISTS archived_vacancies (
    vacancy INTEGER PRIMARY KEY REFERENCES vacancies(id)
);
CREATE TABLE IF NOT EXISTS candidate_notes (
    id INTEGER PRIMARY KEY,
    candidate INTEGER NOT NULL REFERENCES candidates(id),
    body TEXT NOT NULL,
    contact_on TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS notes_candidate ON candidate_notes(candidate, id);
