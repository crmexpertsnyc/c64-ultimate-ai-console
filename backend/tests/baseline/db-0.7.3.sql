-- Empty database as version 0.7.3 made it (schema only).
CREATE TABLE achievement_unlocks (
	id INTEGER NOT NULL, 
	achievement_id INTEGER NOT NULL, 
	game_id INTEGER NOT NULL, 
	profile_id INTEGER NOT NULL, 
	value INTEGER NOT NULL, 
	source VARCHAR(10) NOT NULL, 
	unlocked_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_unlock UNIQUE (achievement_id, profile_id, game_id)
);
CREATE TABLE achievements (
	id INTEGER NOT NULL, 
	game_id INTEGER, 
	"key" VARCHAR(60) NOT NULL, 
	title VARCHAR(80) NOT NULL, 
	description VARCHAR(200) NOT NULL, 
	icon VARCHAR(8) NOT NULL, 
	metric VARCHAR(20) NOT NULL, 
	target INTEGER NOT NULL, 
	source VARCHAR(10) NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE ai_usage (
	day VARCHAR(10) NOT NULL, 
	service VARCHAR(20) NOT NULL, 
	model VARCHAR(80) NOT NULL, 
	calls INTEGER NOT NULL, 
	searches INTEGER NOT NULL, 
	input_tokens INTEGER NOT NULL, 
	output_tokens INTEGER NOT NULL, 
	usd FLOAT NOT NULL, 
	unpriced INTEGER NOT NULL, 
	PRIMARY KEY (day, service, model)
);
CREATE TABLE audit_log (
	id INTEGER NOT NULL, 
	timestamp DATETIME NOT NULL, 
	source VARCHAR(30) NOT NULL, 
	user_command TEXT, 
	intent JSON, 
	operation VARCHAR(100) NOT NULL, 
	api_calls JSON NOT NULL, 
	device_response TEXT, 
	success BOOLEAN NOT NULL, 
	duration_ms FLOAT NOT NULL, 
	error TEXT, 
	PRIMARY KEY (id)
);
CREATE TABLE bbs_boards (
	id INTEGER NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	description TEXT, 
	host VARCHAR(255) NOT NULL, 
	port INTEGER NOT NULL, 
	protocol VARCHAR(10) NOT NULL, 
	location VARCHAR(160), 
	website VARCHAR(400), 
	software VARCHAR(80), 
	petscii VARCHAR(12) NOT NULL, 
	ansi VARCHAR(12) NOT NULL, 
	compat_note VARCHAR(300), 
	sources JSON NOT NULL, 
	review VARCHAR(10) NOT NULL, 
	reviewed_at DATETIME, 
	status VARCHAR(12) NOT NULL, 
	last_check_at DATETIME, 
	last_ok_at DATETIME, 
	last_error VARCHAR(200), 
	fail_count INTEGER NOT NULL, 
	next_check_at DATETIME, 
	listed BOOLEAN NOT NULL, 
	art_url VARCHAR(600), 
	art_page VARCHAR(600), 
	art_checked_at DATETIME, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_bbs_host_port UNIQUE (host, port)
);
CREATE TABLE bbs_import_runs (
	id INTEGER NOT NULL, 
	at DATETIME NOT NULL, 
	results JSON NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE bbs_user_data (
	id INTEGER NOT NULL, 
	board_id INTEGER NOT NULL, 
	profile_id INTEGER NOT NULL, 
	favorite BOOLEAN NOT NULL, 
	notes TEXT, 
	last_connected_at DATETIME, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_bbs_user UNIQUE (board_id, profile_id)
);
CREATE TABLE capability_snapshots (
	id INTEGER NOT NULL, 
	interface_id INTEGER NOT NULL, 
	firmware VARCHAR(40) NOT NULL, 
	fpga VARCHAR(40) NOT NULL, 
	states JSON NOT NULL, 
	at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_capability_firmware UNIQUE (interface_id, firmware, fpga), 
	FOREIGN KEY(interface_id) REFERENCES machine_interfaces (id)
);
CREATE TABLE collection_items (
	id INTEGER NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	platform VARCHAR(30) NOT NULL, 
	edition VARCHAR(120), 
	condition VARCHAR(20), 
	boxed BOOLEAN NOT NULL, 
	complete BOOLEAN NOT NULL, 
	quantity INTEGER NOT NULL, 
	serial VARCHAR(80), 
	notes TEXT, 
	location VARCHAR(80), 
	purchase_price FLOAT, 
	purchase_date VARCHAR(10), 
	value FLOAT, 
	currency VARCHAR(3) NOT NULL, 
	value_source VARCHAR(120), 
	value_at DATETIME, 
	game_id INTEGER, 
	wishlist BOOLEAN NOT NULL, 
	target_price FLOAT, 
	profile_id INTEGER, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE crawl_jobs (
	"key" VARCHAR(40) NOT NULL, 
	every INTEGER, 
	enabled BOOLEAN NOT NULL, 
	last_at DATETIME, 
	last_ok BOOLEAN, 
	last_summary VARCHAR(300), 
	last_error TEXT, 
	last_seconds FLOAT, 
	runs INTEGER NOT NULL, 
	PRIMARY KEY ("key")
);
CREATE TABLE game_issues (
	id INTEGER NOT NULL, 
	created_at DATETIME NOT NULL, 
	last_seen_at DATETIME NOT NULL, 
	game_id INTEGER, 
	title VARCHAR(255) NOT NULL, 
	file_name VARCHAR(255), 
	sha256 VARCHAR(64), 
	source VARCHAR(10) NOT NULL, 
	category VARCHAR(20) NOT NULL, 
	note TEXT, 
	status VARCHAR(15) NOT NULL, 
	resolution TEXT, 
	occurrences INTEGER NOT NULL, 
	worked_at DATETIME, 
	diagnostics JSON NOT NULL, 
	analysis JSON, 
	PRIMARY KEY (id)
);
CREATE TABLE games (
	id INTEGER NOT NULL, 
	group_key VARCHAR(512) NOT NULL, 
	title VARCHAR(255) NOT NULL, 
	normalized_title VARCHAR(255) NOT NULL, 
	alternate_names JSON NOT NULL, 
	publisher VARCHAR(255), 
	year INTEGER, 
	genre VARCHAR(100), 
	category VARCHAR(20) NOT NULL, 
	format VARCHAR(10) NOT NULL, 
	num_disks INTEGER NOT NULL, 
	joystick_port INTEGER, 
	players VARCHAR(20), 
	preferred_launch VARCHAR(30) NOT NULL, 
	load_command VARCHAR(80), 
	run_after_load BOOLEAN NOT NULL, 
	reset_before_load BOOLEAN NOT NULL, 
	startup_delay FLOAT NOT NULL, 
	load_timeout FLOAT NOT NULL, 
	needs_fire BOOLEAN NOT NULL, 
	notes TEXT, 
	tags JSON NOT NULL, 
	cover_url VARCHAR(1024), 
	favorite BOOLEAN NOT NULL, 
	last_played DATETIME, 
	play_count INTEGER NOT NULL, 
	source_root VARCHAR(1024), 
	extra JSON NOT NULL, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE high_scores (
	id INTEGER NOT NULL, 
	game_id INTEGER NOT NULL, 
	profile_id INTEGER NOT NULL, 
	score INTEGER NOT NULL, 
	level INTEGER, 
	source VARCHAR(10) NOT NULL, 
	achieved_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE jukebox_plays (
	id INTEGER NOT NULL, 
	entry_id VARCHAR(64) NOT NULL, 
	category INTEGER NOT NULL, 
	title VARCHAR(200) NOT NULL, 
	composer VARCHAR(120), 
	released VARCHAR(120), 
	song INTEGER, 
	songs INTEGER, 
	station_id INTEGER, 
	played_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE jukebox_stations (
	id INTEGER NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	prompt VARCHAR(300) NOT NULL, 
	description TEXT, 
	tracks JSON NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE library_roots (
	id INTEGER NOT NULL, 
	path VARCHAR(2048) NOT NULL, 
	storage VARCHAR(10) NOT NULL, 
	last_scan DATETIME, 
	file_count INTEGER NOT NULL, 
	last_error TEXT, 
	PRIMARY KEY (id), 
	UNIQUE (path)
);
CREATE TABLE machine_interfaces (
	id INTEGER NOT NULL, 
	machine_id INTEGER NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	"key" VARCHAR(120) NOT NULL, 
	product VARCHAR(80) NOT NULL, 
	firmware VARCHAR(40) NOT NULL, 
	fpga VARCHAR(40) NOT NULL, 
	last_seen DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(machine_id) REFERENCES machines (id), 
	UNIQUE ("key")
);
CREATE TABLE machines (
	id INTEGER NOT NULL, 
	name VARCHAR(60) NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE magazine_issues (
	id INTEGER NOT NULL, 
	series VARCHAR(40) NOT NULL, 
	"key" VARCHAR(300) NOT NULL, 
	identifier VARCHAR(200) NOT NULL, 
	stem VARCHAR(200), 
	text_file VARCHAR(300), 
	text_size INTEGER, 
	title VARCHAR(300) NOT NULL, 
	date VARCHAR(10), 
	number INTEGER, 
	sort INTEGER NOT NULL, 
	fetched_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE magazine_reviews (
	game_id INTEGER NOT NULL, 
	title VARCHAR(255) NOT NULL, 
	reviews JSON NOT NULL, 
	made_at DATETIME NOT NULL, 
	PRIMARY KEY (game_id)
);
CREATE TABLE magazine_series (
	id VARCHAR(40) NOT NULL, 
	fetched_at DATETIME, 
	error VARCHAR(300), 
	PRIMARY KEY (id)
);
CREATE TABLE media (
	id INTEGER NOT NULL, 
	game_id INTEGER NOT NULL, 
	path VARCHAR(2048) NOT NULL, 
	storage VARCHAR(10) NOT NULL, 
	format VARCHAR(10) NOT NULL, 
	disk_number INTEGER NOT NULL, 
	label VARCHAR(100), 
	size INTEGER NOT NULL, 
	mtime FLOAT NOT NULL, 
	missing BOOLEAN NOT NULL, 
	info JSON NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(game_id) REFERENCES games (id) ON DELETE CASCADE, 
	UNIQUE (path)
);
CREATE TABLE media_locations (
	id INTEGER NOT NULL, 
	volume_id INTEGER NOT NULL, 
	path VARCHAR(1024) NOT NULL, 
	path_key VARCHAR(1024) NOT NULL, 
	role VARCHAR(10) NOT NULL, 
	game_id INTEGER, 
	media_id INTEGER, 
	profile_id INTEGER, 
	size INTEGER NOT NULL, 
	sha256 VARCHAR(64), 
	verified VARCHAR(10) NOT NULL, 
	last_seen DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_location_path UNIQUE (volume_id, path_key), 
	FOREIGN KEY(volume_id) REFERENCES storage_volumes (id)
);
CREATE TABLE news_items (
	id INTEGER NOT NULL, 
	guid VARCHAR(400) NOT NULL, 
	source VARCHAR(40) NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	category VARCHAR(24), 
	title VARCHAR(300) NOT NULL, 
	url VARCHAR(600) NOT NULL, 
	summary TEXT, 
	image VARCHAR(600), 
	author VARCHAR(160), 
	release_type VARCHAR(60), 
	download_url VARCHAR(600), 
	csdb_id VARCHAR(20), 
	video_id VARCHAR(20), 
	playable BOOLEAN NOT NULL, 
	game_id INTEGER, 
	stats JSON, 
	popularity FLOAT, 
	trend FLOAT, 
	stats_at DATETIME, 
	published_at DATETIME NOT NULL, 
	fetched_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_news_guid UNIQUE (guid)
);
CREATE TABLE playlists (
	id INTEGER NOT NULL, 
	name VARCHAR(120) NOT NULL, 
	prompt VARCHAR(300) NOT NULL, 
	description TEXT, 
	items JSON NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE price_watches (
	id INTEGER NOT NULL, 
	"query" VARCHAR(120) NOT NULL, 
	max_price FLOAT, 
	currency VARCHAR(3) NOT NULL, 
	collection_item_id INTEGER, 
	active BOOLEAN NOT NULL, 
	lowest FLOAT, 
	alerted JSON NOT NULL, 
	checked_at DATETIME, 
	created_at DATETIME NOT NULL, 
	extra JSON, 
	PRIMARY KEY (id)
);
CREATE TABLE profiles (
	id INTEGER NOT NULL, 
	name VARCHAR(40) NOT NULL, 
	emoji VARCHAR(8) NOT NULL, 
	color VARCHAR(9) NOT NULL, 
	kids BOOLEAN NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE ratings (
	id INTEGER NOT NULL, 
	profile_id INTEGER NOT NULL, 
	title_key VARCHAR(255) NOT NULL, 
	title VARCHAR(255) NOT NULL, 
	game_id INTEGER, 
	value INTEGER NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_ratings_profile_title UNIQUE (profile_id, title_key)
);
CREATE TABLE retro_event_state (
	"key" VARCHAR(40) NOT NULL, 
	value JSON NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY ("key")
);
CREATE TABLE retro_events (
	id INTEGER NOT NULL, 
	source VARCHAR(10) NOT NULL, 
	ext_id VARCHAR(200) NOT NULL, 
	name VARCHAR(200) NOT NULL, 
	type VARCHAR(120), 
	start DATE NOT NULL, 
	"end" DATE NOT NULL, 
	city VARCHAR(120), 
	country VARCHAR(80), 
	region VARCHAR(10), 
	scope VARCHAR(12), 
	url VARCHAR(600), 
	page_url VARCHAR(600), 
	stream_url VARCHAR(600), 
	image VARCHAR(600), 
	tagline VARCHAR(200), 
	notes TEXT, 
	hidden BOOLEAN NOT NULL, 
	details_at DATETIME, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_retro_events_ext_id UNIQUE (ext_id)
);
CREATE TABLE storage_volumes (
	id INTEGER NOT NULL, 
	interface_id INTEGER, 
	root VARCHAR(60) NOT NULL, 
	label VARCHAR(80) NOT NULL, 
	available BOOLEAN NOT NULL, 
	last_seen DATETIME, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_volume_root UNIQUE (interface_id, root), 
	FOREIGN KEY(interface_id) REFERENCES machine_interfaces (id)
);
CREATE TABLE sync_rules (
	id INTEGER NOT NULL, 
	volume_id INTEGER NOT NULL, 
	folder VARCHAR(1024) NOT NULL, 
	selection VARCHAR(20) NOT NULL, 
	automatic BOOLEAN NOT NULL, 
	"trigger" VARCHAR(10) NOT NULL, 
	last_run DATETIME, 
	PRIMARY KEY (id), 
	FOREIGN KEY(volume_id) REFERENCES storage_volumes (id)
);
CREATE TABLE taste_events (
	id INTEGER NOT NULL, 
	timestamp DATETIME NOT NULL, 
	kind VARCHAR(20) NOT NULL, 
	profile_id INTEGER NOT NULL, 
	game_id INTEGER, 
	title VARCHAR(255), 
	title_key VARCHAR(255), 
	text VARCHAR(300), 
	value FLOAT NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE transfer_items (
	id INTEGER NOT NULL, 
	job_id INTEGER NOT NULL, 
	name VARCHAR(255) NOT NULL, 
	origin JSON NOT NULL, 
	path VARCHAR(1024) NOT NULL, 
	game_id INTEGER, 
	media_id INTEGER, 
	state VARCHAR(14) NOT NULL, 
	size INTEGER NOT NULL, 
	sha256 VARCHAR(64), 
	attempts INTEGER NOT NULL, 
	started_write BOOLEAN NOT NULL, 
	verified VARCHAR(10) NOT NULL, 
	error TEXT, 
	seconds FLOAT NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(job_id) REFERENCES transfer_jobs (id)
);
CREATE TABLE transfer_jobs (
	id INTEGER NOT NULL, 
	created_at DATETIME NOT NULL, 
	finished_at DATETIME, 
	volume_id INTEGER NOT NULL, 
	folder VARCHAR(1024) NOT NULL, 
	source VARCHAR(30) NOT NULL, 
	state VARCHAR(14) NOT NULL, 
	allow_interrupt BOOLEAN NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(volume_id) REFERENCES storage_volumes (id)
);
CREATE INDEX ix_achievement_unlocks_achievement_id ON achievement_unlocks (achievement_id);
CREATE INDEX ix_achievement_unlocks_game_id ON achievement_unlocks (game_id);
CREATE INDEX ix_achievement_unlocks_profile_id ON achievement_unlocks (profile_id);
CREATE INDEX ix_achievements_game_id ON achievements (game_id);
CREATE INDEX ix_audit_log_timestamp ON audit_log (timestamp);
CREATE INDEX ix_bbs_boards_host ON bbs_boards (host);
CREATE INDEX ix_bbs_boards_review ON bbs_boards (review);
CREATE INDEX ix_bbs_user_data_board_id ON bbs_user_data (board_id);
CREATE INDEX ix_bbs_user_data_profile_id ON bbs_user_data (profile_id);
CREATE INDEX ix_capability_snapshots_interface_id ON capability_snapshots (interface_id);
CREATE INDEX ix_collection_items_game_id ON collection_items (game_id);
CREATE INDEX ix_collection_items_kind ON collection_items (kind);
CREATE INDEX ix_collection_items_wishlist ON collection_items (wishlist);
CREATE INDEX ix_game_issues_category ON game_issues (category);
CREATE INDEX ix_game_issues_created_at ON game_issues (created_at);
CREATE INDEX ix_game_issues_game_id ON game_issues (game_id);
CREATE INDEX ix_game_issues_sha256 ON game_issues (sha256);
CREATE INDEX ix_game_issues_status ON game_issues (status);
CREATE INDEX ix_games_favorite ON games (favorite);
CREATE UNIQUE INDEX ix_games_group_key ON games (group_key);
CREATE INDEX ix_games_last_played ON games (last_played);
CREATE INDEX ix_games_normalized_title ON games (normalized_title);
CREATE INDEX ix_games_title ON games (title);
CREATE INDEX ix_high_scores_game_id ON high_scores (game_id);
CREATE INDEX ix_high_scores_profile_id ON high_scores (profile_id);
CREATE INDEX ix_jukebox_plays_played_at ON jukebox_plays (played_at);
CREATE INDEX ix_jukebox_stations_created_at ON jukebox_stations (created_at);
CREATE INDEX ix_machine_interfaces_machine_id ON machine_interfaces (machine_id);
CREATE UNIQUE INDEX ix_magazine_issues_key ON magazine_issues ("key");
CREATE INDEX ix_magazine_issues_series ON magazine_issues (series);
CREATE INDEX ix_media_game_id ON media (game_id);
CREATE INDEX ix_media_locations_game_id ON media_locations (game_id);
CREATE INDEX ix_media_locations_media_id ON media_locations (media_id);
CREATE INDEX ix_media_locations_profile_id ON media_locations (profile_id);
CREATE INDEX ix_media_locations_volume_id ON media_locations (volume_id);
CREATE INDEX ix_news_items_kind ON news_items (kind);
CREATE INDEX ix_news_items_popularity ON news_items (popularity);
CREATE INDEX ix_news_items_published_at ON news_items (published_at);
CREATE INDEX ix_news_items_source ON news_items (source);
CREATE INDEX ix_price_watches_collection_item_id ON price_watches (collection_item_id);
CREATE INDEX ix_ratings_profile_id ON ratings (profile_id);
CREATE INDEX ix_ratings_title_key ON ratings (title_key);
CREATE INDEX ix_retro_events_country ON retro_events (country);
CREATE INDEX ix_retro_events_end ON retro_events ("end");
CREATE INDEX ix_retro_events_hidden ON retro_events (hidden);
CREATE INDEX ix_retro_events_region ON retro_events (region);
CREATE INDEX ix_retro_events_scope ON retro_events (scope);
CREATE INDEX ix_retro_events_source ON retro_events (source);
CREATE INDEX ix_retro_events_start ON retro_events (start);
CREATE INDEX ix_storage_volumes_interface_id ON storage_volumes (interface_id);
CREATE INDEX ix_taste_events_game_id ON taste_events (game_id);
CREATE INDEX ix_taste_events_kind ON taste_events (kind);
CREATE INDEX ix_taste_events_profile_id ON taste_events (profile_id);
CREATE INDEX ix_taste_events_timestamp ON taste_events (timestamp);
CREATE INDEX ix_taste_events_title_key ON taste_events (title_key);
CREATE INDEX ix_transfer_items_job_id ON transfer_items (job_id);
CREATE INDEX ix_transfer_jobs_created_at ON transfer_jobs (created_at);
CREATE INDEX ix_transfer_jobs_state ON transfer_jobs (state);
CREATE UNIQUE INDEX uq_ratings_profile_title ON ratings (profile_id, title_key);
