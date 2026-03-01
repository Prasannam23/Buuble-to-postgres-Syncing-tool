

create table orders (
  id            text primary key,              
  bubble_id     text unique,                  
  customer_name text,
  book_title    text,
  quantity      integer,
  status        text,
  tracking_note text,
  version       integer not null default 1,   
  last_writer   text not null default 'app',  
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now()   -
);

create function bump_version() returns trigger as $$
begin
  new.version    := old.version + 1;
  new.updated_at := now();
  return new;
end $$ language plpgsql;

create trigger orders_bump before update on orders
  for each row execute function bump_version();


create table sync_state (
  order_id  text primary key references orders(id) on delete cascade,
  base      jsonb not null,
  bubble_id text,
  synced_at timestamptz not null default now()
);

create table sync_conflicts (
  id           bigserial primary key,
  order_id     text not null,
  field        text not null,
  pg_value     jsonb,
  bubble_value jsonb,
  base_value   jsonb,
  owner        text,
  status       text not null default 'open'
               check (status in ('open', 'resolved', 'auto_resolved')),
  resolution   text,
  detected_at  timestamptz not null default now(),
  resolved_at  timestamptz,
  alerted_at   timestamptz,
  ai_suggestion jsonb
);

create unique index one_open_conflict_per_field
  on sync_conflicts (order_id, field) where status = 'open';

create table sync_log (
  id        bigserial primary key,
  at        timestamptz not null default now(),
  order_id  text,
  direction text,           
  fields    jsonb,
  note      text
);
