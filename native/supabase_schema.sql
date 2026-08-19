-- OfferVerify native — run once in Supabase SQL Editor.

create table if not exists public.analyses (
  id uuid primary key,
  created_at timestamptz not null default now(),
  file_name text,
  verdict text not null,
  verdict_color text,
  overall_score int not null,
  recommended_action text,
  summary text,
  score_breakdown jsonb,
  flags jsonb,
  letter_summary jsonb,
  penalties jsonb,
  image_details jsonb,
  hard_gate_triggered boolean default false,
  hard_gate_reason text,
  processing_time_ms int,
  file_size_kb int,
  usage jsonb,
  report_html_path text,
  report_pdf_path text
);

create index if not exists analyses_created_at_idx on public.analyses (created_at desc);

-- Public bucket: report links are already unguessable (uuid-named), and this
-- matches native's current no-auth posture (see native/CLAUDE.md — auth is a
-- known, deliberately deferred gap, same as production's).
insert into storage.buckets (id, name, public)
values ('reports', 'reports', true)
on conflict (id) do nothing;
