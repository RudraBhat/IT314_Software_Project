-- SYNTHETIC data for load testing only, applied to the throwaway database of docker-compose.load.yml.
-- Every row is marked as simulated. Volumes are meant to resemble an active disaster season:
-- 5,000 incidents, 300 alerts and 150 shelters spread over Gujarat.
\set ON_ERROR_STOP on
BEGIN;

SELECT setseed(0.314);

WITH people AS (
    SELECT (SELECT user_id FROM users ORDER BY created_at, user_id LIMIT 1) AS reporter,
           (SELECT u.user_id FROM users u JOIN roles r ON r.role_id = u.role_id
            WHERE r.code = 'DISASTER_MGMT' ORDER BY u.created_at, u.user_id LIMIT 1) AS verifier
),
places(district, lat, lon) AS (
    VALUES ('Ahmedabad', 23.0225, 72.5714), ('Surat', 21.1702, 72.8311), ('Vadodara', 22.3072, 73.1812),
           ('Rajkot', 22.3039, 70.8022), ('Jamnagar', 22.4707, 70.0577), ('Bhavnagar', 21.7645, 72.1519),
           ('Kachchh', 23.2420, 69.6669), ('Porbandar', 21.6417, 69.6293)
),
numbered AS (
    SELECT n,
           (ARRAY['SUBMITTED', 'VERIFIED', 'VERIFIED', 'VERIFIED', 'DISPATCHED', 'RESOLVED', 'CLOSED', 'REJECTED'])
               [1 + (n % 8)]::incident_status AS status,
           (ARRAY['CYCLONE', 'INDUSTRIAL_FIRE', 'URBAN_FLOODING'])[1 + (n % 3)]::scenario_type AS scenario,
           (ARRAY['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'])[1 + (n % 4)]::priority_level AS priority,
           1 + (n % 8) AS place,
           now() - (n % 43200) * INTERVAL '1 minute' AS submitted_at
    FROM generate_series(1, 5000) AS n
),
located AS (
    SELECT numbered.*, p.district,
           round((p.lat + (random() - 0.5) * 0.10)::numeric, 6) AS lat,
           round((p.lon + (random() - 0.5) * 0.10)::numeric, 6) AS lon
    FROM numbered
    JOIN (SELECT row_number() OVER () AS place, * FROM places) p USING (place)
)
INSERT INTO incidents (
    incident_ref, reporter_id, scenario, description, reported_urgency, people_affected, status,
    verified_priority, verified_by, verified_at, location_source, latitude, longitude, address_text,
    district, is_simulated, source, submitted_at, closed_at
)
SELECT 'LOAD-' || lpad(l.n::text, 6, '0'), people.reporter, l.scenario,
       'Synthetic load test incident ' || l.n, l.priority, l.n % 200, l.status,
       CASE WHEN l.status IN ('SUBMITTED', 'REJECTED') THEN NULL ELSE l.priority END,
       CASE WHEN l.status IN ('SUBMITTED', 'REJECTED') THEN NULL ELSE people.verifier END,
       CASE WHEN l.status IN ('SUBMITTED', 'REJECTED') THEN NULL ELSE l.submitted_at END,
       'GPS', l.lat, l.lon, l.district || ' (synthetic)', l.district, TRUE, 'LOAD_TEST', l.submitted_at,
       CASE WHEN l.status = 'CLOSED' THEN l.submitted_at + INTERVAL '2 hours' END
FROM located l CROSS JOIN people;

INSERT INTO external_alerts (
    source, source_uid, event_type, severity, area_text, latitude, longitude, is_fallback,
    effective_at, expires_at
)
SELECT (ARRAY['SACHET', 'GDACS', 'IMD'])[1 + (n % 3)], 'load-' || n,
       (ARRAY['CYCLONE', 'INDUSTRIAL_FIRE', 'URBAN_FLOODING'])[1 + (n % 3)],
       (ARRAY['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'])[1 + (n % 4)],
       'Gujarat (synthetic)', 21 + (n % 30) * 0.08, 70 + (n % 40) * 0.08, TRUE,
       now() - n * INTERVAL '1 minute', now() + INTERVAL '2 days'
FROM generate_series(1, 300) AS n;

INSERT INTO shelters (
    name, type, address_text, district, latitude, longitude, total_capacity, current_occupancy,
    status, is_simulated
)
SELECT 'Synthetic shelter ' || n, (ARRAY['SHELTER', 'RELIEF_CAMP', 'MEDICAL_POST'])[1 + (n % 3)],
       'Synthetic address ' || n, 'Ahmedabad', 22.9 + (n % 20) * 0.01, 72.4 + (n % 25) * 0.01,
       500, n % 500, 'OPERATIONAL', TRUE
FROM generate_series(1, 150) AS n;

COMMIT;

ANALYZE;
