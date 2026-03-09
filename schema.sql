-- ============================================================
-- Bus Safety System — Supabase Schema
-- Run this once in your Supabase SQL editor (Dashboard → SQL)
-- ============================================================

create extension if not exists "uuid-ossp";

-- ── Buses ────────────────────────────────────────────────────
create table if not exists buses (
    id         uuid primary key default gen_random_uuid(),
    plate_no   text unique not null,
    route      text,
    status     text not null default 'active'
                   check (status in ('active','inactive','maintenance')),
    created_at timestamptz not null default now()
);

-- ── Telemetry (every N seconds from edge service) ────────────
create table if not exists telemetry (
    id              bigserial primary key,
    bus_id          uuid        not null references buses(id) on delete cascade,
    ts              timestamptz not null default now(),
    gas_raw         integer,
    gas_voltage     float,
    gas_quality     text,
    temp_c          float,
    humidity        float,
    noise_db        float,
    gps_lat         float,
    gps_lon         float,
    gps_satellites  integer,
    gps_altitude_m  float,
    gps_speed_kmh   float
);

create index if not exists telemetry_bus_ts on telemetry(bus_id, ts desc);

-- ── Events / Alerts ──────────────────────────────────────────
create table if not exists events (
    id              bigserial primary key,
    bus_id          uuid        not null references buses(id) on delete cascade,
    ts              timestamptz not null default now(),
    type            text        not null,   -- danger_zone | gas_high | noise_high | temp_high
    severity        text        not null check (severity in ('info','warning','critical')),
    message         text,
    snapshot_url    text,
    acknowledged    boolean     not null default false,
    acknowledged_at timestamptz,
    acknowledged_by text
);

create index if not exists events_bus_ts    on events(bus_id, ts desc);
create index if not exists events_unacked   on events(acknowledged) where acknowledged = false;

-- ── Enable Realtime on both tables ───────────────────────────
alter publication supabase_realtime add table telemetry;
alter publication supabase_realtime add table events;

-- ── Supabase Storage bucket for snapshots ────────────────────
-- Run in Dashboard → Storage as well:
-- create bucket "snapshots" with public access

-- ── Sample bus record ────────────────────────────────────────
insert into buses (plate_no, route) values ('BUS-001', 'Route A')
on conflict do nothing;
