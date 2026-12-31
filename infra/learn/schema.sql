CREATE TABLE IF NOT EXISTS daily (
 day TEXT PRIMARY KEY, scheduled INTEGER NOT NULL, lease TEXT,
 until_ms INTEGER, attempts INTEGER NOT NULL DEFAULT 0,
 completed INTEGER, report TEXT
);
CREATE TABLE IF NOT EXISTS menus (
 source TEXT PRIMARY KEY, digest TEXT NOT NULL, titles TEXT NOT NULL,
 changed TEXT NOT NULL, confirmed TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS revisions (
 source TEXT NOT NULL, day TEXT NOT NULL, digest TEXT NOT NULL,
 added TEXT NOT NULL, removed TEXT NOT NULL, PRIMARY KEY(source, day)
);
CREATE TABLE IF NOT EXISTS candidates (
 branch TEXT NOT NULL, food TEXT NOT NULL, basis TEXT NOT NULL, title TEXT NOT NULL,
 first_seen TEXT NOT NULL, last_seen TEXT NOT NULL,
 PRIMARY KEY(branch,food,basis,title)
);
CREATE TABLE IF NOT EXISTS learning_release (
 revision INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL UNIQUE,
 decision TEXT NOT NULL, entries TEXT NOT NULL, evaluation TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS food_trends (
 market TEXT PRIMARY KEY, learned TEXT NOT NULL, expires TEXT NOT NULL, payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS knowledge_scan (day TEXT PRIMARY KEY, summary TEXT NOT NULL);
