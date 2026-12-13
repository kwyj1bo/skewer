-- Role for the assistant's text-to-SQL. Queries run under SET LOCAL ROLE
-- skewer_readonly, so even a query that slipped past the parser can only
-- read these tables. NOLOGIN: nobody connects as it directly.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'skewer_readonly') THEN
        CREATE ROLE skewer_readonly NOLOGIN;
    END IF;
EXCEPTION WHEN duplicate_object OR unique_violation THEN
    NULL; -- created concurrently by another database's migration (roles are cluster-wide)
END
$$;
GRANT USAGE ON SCHEMA public TO skewer_readonly;
GRANT SELECT ON games, game_moves, mistakes, positions TO skewer_readonly;
GRANT skewer_readonly TO CURRENT_USER;
