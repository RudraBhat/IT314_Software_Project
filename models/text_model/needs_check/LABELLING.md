# Help-need labels for the Gujarat check set

Labels for `/analyze-needs` on Gujarat-themed posts in five languages. The texts are **not** stored here. Each label row points to a row of Dhruvil's multilingual files in `models/text_classifier/data/` by row number and text hash. The texts are synthetic (team-authored), so these labels check behaviour on Gujarat-style wording. They do not measure accuracy on real posts.

- `labels_dev.csv`: a sample from `disaster_multilingual_train_v2_15000.csv`. Used to find what the word list misses and to fix it.
- `labels_test.csv`: rows of `tweets_multilingual.csv` (Dhruvil's held-out test file). Labelled before the tagger was run on them, and scored once. Never used to change the word list.

Labelled by Claude (AI assistant) for Rudra, following the rules below. **Rudra (native Gujarati/Hindi speaker) should re-check them.** Change a label only by correcting the CSV, never by looking at what the tagger outputs.

## Rules

Tag a need only when the post says that people **need, lack, ask for, or are clearly in a situation requiring** it. Describing the hazard is not a need.

| Tag | Tag when the post says… | Do not tag |
|---|---|---|
| `water` | drinking water is short or needed, or water tankers or pouches are asked for or sent | flood water, rising water, waterlogging, rain |
| `food` | food, rations or food packets are needed, short, asked for or distributed; people are hungry | crop damage alone; restaurants; food as a metaphor |
| `shelter` | homes are destroyed, collapsed or washed away; people are homeless, displaced or evacuated; they ask where a shelter or relief camp is, or are moved to one | a building only "damaged" (cracks, plaster) with people still inside; schools closed |
| `medical_help` | people are injured, sick, unconscious, have breathing trouble or heatstroke, or need a doctor, ambulance, medicine or oxygen; or are admitted to hospital | "no injuries reported"; hospital mentioned only as a place |
| `search_and_rescue` | people are trapped, stranded, missing, buried or cannot be contacted; a rescue team, boat or NDRF/SDRF is asked for or rescuing people; a boat or fishermen have not returned from sea | fire brigade asked for to put out a fire with no one trapped; general warnings to fishermen not to go to sea |

- A post can have several tags or none.
- Mark `unclear=1` when a native speaker should decide.
- Metaphors ("exam was a flood of questions"), opinions and plain news without a need get no tags.
