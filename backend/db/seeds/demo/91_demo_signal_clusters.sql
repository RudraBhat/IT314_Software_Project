-- DEVELOPMENT ONLY: SYNTHETIC sample alerts for testing multi-alarm clustering.
BEGIN;

INSERT INTO source_signals (source, source_uid, content_text, language, location_text, latitude, longitude,
                            location_precision, ai_label, ai_confidence, ai_details, status, is_simulated, raw_payload, created_at)
VALUES
  -- Cluster 1: 4 flood + help alarms across 2.4 km & 8 hours in Surat (Adajan -> Rander -> Pal)
  ('REPLAY', 'sample-cluster-flood-a1',
   'SYNTHETIC SAMPLE: Water is rising fast on the service road near Adajan Patiya underpass; two-wheelers are stuck.',
   'en', 'Adajan Patiya, Surat', 21.196000, 72.793000, 'EXACT', 'URBAN_FLOODING', 0.880,
   '{"needs": {"tags": ["search_and_rescue"]}}'::jsonb, 'PENDING', TRUE,
   '{"dataset": "signal_matching_demo", "synthetic": true}', now() - interval '8 hours'),
  ('REPLAY', 'sample-cluster-flood-a2',
   'SYNTHETIC SAMPLE: Heavy waterlogging at Adajan, vehicles stuck in the underpass, road looks flooded.',
   'en', 'Adajan Patiya, Surat', 21.199500, 72.795000, 'EXACT', 'URBAN_FLOODING', 0.840,
   '{"needs": {"tags": ["search_and_rescue"]}}'::jsonb, 'PENDING', TRUE,
   '{"dataset": "signal_matching_demo", "synthetic": true}', now() - interval '5 hours'),
  ('REPLAY', 'sample-cluster-flood-a3',
   'SYNTHETIC SAMPLE: Family stranded on first floor near Rander bridge after Adajan canal overflow; need drinking water and rescue boat.',
   'en', 'Rander Bridge, Surat', 21.211000, 72.789000, 'EXACT', 'URBAN_FLOODING', 0.860,
   '{"needs": {"tags": ["water", "search_and_rescue"]}}'::jsonb, 'PENDING', TRUE,
   '{"dataset": "signal_matching_demo", "synthetic": true}', now() - interval '2 hours'),
  ('BLUESKY', 'sample-cluster-flood-a4',
   'SYNTHETIC SAMPLE: Elderly resident needs medical help and water packets near Pal road waterlogging.',
   'en', 'Pal Road, Adajan, Surat', 21.193000, 72.779000, 'EXACT', NULL, NULL,
   '{"needs": {"tags": ["water", "medical_help"]}}'::jsonb, 'PENDING', TRUE,
   '{"dataset": "signal_matching_demo", "synthetic": true}', now() - interval '35 minutes'),

  -- Cluster 2: 3 fire + smoke + medical help alarms in Vatva GIDC (1.6 km apart)
  ('REPLAY', 'sample-cluster-fire-b1',
   'SYNTHETIC SAMPLE: Thick black smoke rising from storage godown near Vatva Phase 4.',
   'en', 'Vatva GIDC Phase 4, Ahmedabad', 22.958000, 72.636000, 'EXACT', 'INDUSTRIAL_FIRE', 0.850,
   NULL, 'PENDING', TRUE,
   '{"dataset": "signal_matching_demo", "synthetic": true}', now() - interval '90 minutes'),
  ('REPLAY', 'sample-cluster-fire-b2',
   'SYNTHETIC SAMPLE: Flames spreading at Vatva chemical warehouse, workers evacuated, ambulance needed for smoke inhalation.',
   'en', 'Vatva Phase 4, Ahmedabad', 22.966000, 72.642000, 'EXACT', 'INDUSTRIAL_FIRE', 0.890,
   '{"needs": {"tags": ["medical_help"]}}'::jsonb, 'PENDING', TRUE,
   '{"dataset": "signal_matching_demo", "synthetic": true}', now() - interval '55 minutes'),
  ('REPLAY', 'sample-cluster-fire-b3',
   'SYNTHETIC SAMPLE: Fire brigade requested on Vatva access road, heavy smoke visible 1.5 km away.',
   'en', 'Vatva Access Road, Ahmedabad', 22.952000, 72.645000, 'EXACT', 'OTHER', 0.550,
   '{"needs": {"tags": ["search_and_rescue"]}}'::jsonb, 'PENDING', TRUE,
   '{"dataset": "signal_matching_demo", "synthetic": true}', now() - interval '25 minutes'),

  -- Negative check: Both labeled OTHER at same pin, one fire and one flood -> must NOT cluster
  ('REPLAY', 'sample-cluster-other-fire',
   'SYNTHETIC SAMPLE: Smoke and flames visible near the storage yard outside Surat.',
   'en', 'Surat', 21.170200, 72.831100, 'EXACT', 'OTHER', 0.510,
   NULL, 'PENDING', TRUE,
   '{"dataset": "signal_matching_demo", "synthetic": true}', now() - interval '40 minutes'),
  ('REPLAY', 'sample-cluster-other-flood',
   'SYNTHETIC SAMPLE: Water is rising beside the Tapi river embankment in Surat.',
   'en', 'Surat', 21.170200, 72.831100, 'EXACT', 'OTHER', 0.520,
   NULL, 'PENDING', TRUE,
   '{"dataset": "signal_matching_demo", "synthetic": true}', now() - interval '38 minutes'),

  -- Approximate location social posts (clustered only when "Include approximate" is enabled)
  ('GNEWS', 'sample-cluster-approx-1',
   'SYNTHETIC SAMPLE: Severe waterlogging disrupts traffic near Dumas road and Piplod.',
   'en', 'Dumas Road, Surat', 21.170200, 72.831100, 'DISTRICT_CENTROID', 'URBAN_FLOODING', 0.780,
   NULL, 'PENDING', TRUE,
   '{"dataset": "signal_matching_demo", "synthetic": true}', now() - interval '3 hours'),
  ('BLUESKY', 'sample-cluster-approx-2',
   'SYNTHETIC SAMPLE: Buses stuck in Piplod Dumas road flooding, commuters asking for rescue.',
   'en', 'Piplod, Surat', 21.170200, 72.831100, 'DISTRICT_CENTROID', 'URBAN_FLOODING', 0.800,
   '{"needs": {"tags": ["search_and_rescue"]}}'::jsonb, 'PENDING', TRUE,
   '{"dataset": "signal_matching_demo", "synthetic": true}', now() - interval '2 hours'),

  -- Same kind of event but far away (Rajkot): must NOT cluster with Surat
  ('REPLAY', 'sample-cluster-flood-far',
   'SYNTHETIC SAMPLE: Canal overflowing near the low bridge, water entering nearby lanes.',
   'en', 'Rajkot', 22.303900, 70.802200, 'EXACT', 'URBAN_FLOODING', 0.860,
   NULL, 'PENDING', TRUE,
   '{"dataset": "signal_matching_demo", "synthetic": true}', now() - interval '30 minutes'),

  -- No coordinates: listed under unlocated
  ('REPLAY', 'sample-cluster-no-location',
   'SYNTHETIC SAMPLE: Flooding reported around Adajan Patiya but the sender gave no exact location.',
   'en', NULL, NULL, NULL, 'NONE', 'URBAN_FLOODING', 0.700,
   NULL, 'PENDING', TRUE,
   '{"dataset": "signal_matching_demo", "synthetic": true}', now() - interval '25 minutes')
ON CONFLICT (source, source_uid) DO NOTHING;

COMMIT;
