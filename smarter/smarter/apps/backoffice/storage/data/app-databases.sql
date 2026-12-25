-- The stored procedures with which Smarter manages the databases of its users' apps (ADR-054).
--
-- manage.py initialize_app_storage runs this file on the database server, as its administrator. Each procedure then
-- runs with the administrator's rights, whoever calls it, and refuses every name that isn't an app's:
-- app_ and lowercase letters, digits and underscores. The account that Smarter calls them as may run those that the
-- command grants it, by name, and nothing else.
--
-- An app's database has two logins: <name>_owner, the person's, and <name>_app, the app's.
--
-- Each statement ends with $$ on a line of its own, because a procedure's body has semicolons in it.

CREATE OR REPLACE PROCEDURE check_app_name(IN app_name VARCHAR(64))
BEGIN
    -- BINARY compares the letters' case too.
    IF app_name IS NULL OR NOT (BINARY app_name REGEXP '^app_[a-z0-9_]{1,50}$') THEN
        SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'not the name of an app database';
    END IF;
END
$$

CREATE OR REPLACE PROCEDURE run_statement(IN statement_text TEXT)
SQL SECURITY INVOKER
BEGIN
    -- runs with its caller's rights: the administrator's when a procedure below calls it, and those of the account
    -- itself if the account ever called it directly.
    -- a statement whose names are values can only be run as text.
    EXECUTE IMMEDIATE statement_text;
END
$$

CREATE OR REPLACE PROCEDURE open_app_database(IN app_name VARCHAR(64))
BEGIN
    -- lets both logins add data. In a GRANT, an underscore stands for any character, so each one is escaped.
    DECLARE pattern VARCHAR(128);
    CALL check_app_name(app_name);
    SET pattern = REPLACE(app_name, '_', '\\_');
    CALL run_statement(CONCAT(
        'GRANT SELECT, INSERT, UPDATE, DELETE, CREATE, DROP, ALTER, INDEX, REFERENCES, CREATE VIEW, SHOW VIEW, ',
        'TRIGGER, CREATE TEMPORARY TABLES, LOCK TABLES ON `', pattern, '`.* TO ''', app_name, '_owner''@''%'''
    ));
    CALL run_statement(CONCAT(
        'GRANT SELECT, INSERT, UPDATE, DELETE ON `', pattern, '`.* TO ''', app_name, '_app''@''%'''
    ));
END
$$

CREATE OR REPLACE PROCEDURE close_app_database(IN app_name VARCHAR(64))
BEGIN
    -- stops both logins from adding data. They can still read it, and delete it to make room. The owner keeps the
    -- right to triggers, without which a backup can't read them.
    DECLARE pattern VARCHAR(128);
    CALL check_app_name(app_name);
    SET pattern = REPLACE(app_name, '_', '\\_');
    CALL run_statement(CONCAT(
        'REVOKE INSERT, UPDATE, CREATE, ALTER, INDEX, CREATE TEMPORARY TABLES ON `', pattern,
        '`.* FROM ''', app_name, '_owner''@''%'''
    ));
    CALL run_statement(CONCAT(
        'REVOKE INSERT, UPDATE ON `', pattern, '`.* FROM ''', app_name, '_app''@''%'''
    ));
END
$$

CREATE OR REPLACE PROCEDURE create_app_database(
    IN app_name VARCHAR(64), IN owner_password VARCHAR(128), IN app_password VARCHAR(128)
)
BEGIN
    -- creates the database and its logins, or gives existing logins these passwords.
    CALL check_app_name(app_name);
    CALL run_statement(CONCAT(
        'CREATE DATABASE IF NOT EXISTS `', app_name, '` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci'
    ));
    CALL run_statement(CONCAT('CREATE USER IF NOT EXISTS ''', app_name, '_owner''@''%'''));
    CALL run_statement(CONCAT('CREATE USER IF NOT EXISTS ''', app_name, '_app''@''%'''));
    -- the limits keep one app from using up the server that every app shares. A statement's time is in seconds.
    CALL run_statement(CONCAT(
        'ALTER USER ''', app_name, '_owner''@''%'' IDENTIFIED BY ', QUOTE(owner_password),
        ' WITH MAX_USER_CONNECTIONS 5 MAX_STATEMENT_TIME 300'
    ));
    CALL run_statement(CONCAT(
        'ALTER USER ''', app_name, '_app''@''%'' IDENTIFIED BY ', QUOTE(app_password),
        ' WITH MAX_USER_CONNECTIONS 20 MAX_STATEMENT_TIME 30'
    ));
    CALL open_app_database(app_name);
END
$$

CREATE OR REPLACE PROCEDURE drop_app_database(IN app_name VARCHAR(64))
BEGIN
    -- deletes the database, its data and its logins for good.
    CALL check_app_name(app_name);
    CALL run_statement(CONCAT('DROP DATABASE IF EXISTS `', app_name, '`'));
    CALL run_statement(CONCAT('DROP USER IF EXISTS ''', app_name, '_owner''@''%'', ''', app_name, '_app''@''%'''));
END
$$

CREATE OR REPLACE PROCEDURE app_database_sizes()
BEGIN
    -- the bytes of each app database's tables and indexes. In LIKE, \_ is an underscore, and % any characters.
    SELECT s.SCHEMA_NAME AS name, CAST(COALESCE(SUM(t.DATA_LENGTH + t.INDEX_LENGTH), 0) AS UNSIGNED) AS bytes
    FROM information_schema.SCHEMATA AS s
    LEFT JOIN information_schema.TABLES AS t ON t.TABLE_SCHEMA = s.SCHEMA_NAME
    WHERE s.SCHEMA_NAME LIKE 'app\_%'
    GROUP BY s.SCHEMA_NAME
    ORDER BY s.SCHEMA_NAME;
END
$$
