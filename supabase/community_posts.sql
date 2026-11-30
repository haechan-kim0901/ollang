-- 2026-11-30 Supabase 에 적용한 내용 (기록용)
create table public.posts (
  id bigint generated always as identity primary key,
  show_id text not null check (char_length(show_id) between 1 and 60),
  cat text not null check (cat in ('line','goods','lost','transit','etc')),
  nick text not null default '' check (char_length(nick) <= 12),
  auto_no text not null default '' check (auto_no ~ '^(\d{4})?$'),
  body text not null check (char_length(body) between 1 and 200),
  created_at timestamptz not null default now()
);
create index posts_show_idx on public.posts (show_id, created_at desc);

-- 지우기용 비밀 값, 기기 번호 (공개 키로는 읽을 수 없음)
create table public.post_secrets (
  post_id bigint primary key references public.posts(id) on delete cascade,
  token_hash text not null,
  client_id text not null,
  created_at timestamptz not null default now()
);
create index post_secrets_client_idx on public.post_secrets (client_id, created_at desc);

alter table public.posts enable row level security;
alter table public.post_secrets enable row level security;
create policy "anyone can read posts" on public.posts for select to anon, authenticated using (true);
revoke insert, update, delete, truncate on public.posts from anon, authenticated;
revoke all on public.post_secrets from anon, authenticated;

create or replace function public.add_post(p_show text, p_cat text, p_nick text, p_auto text, p_body text, p_client text, p_token text)
returns public.posts
language plpgsql security definer set search_path = public, extensions
as $$
declare
  b text := btrim(regexp_replace(coalesce(p_body,''), '\s+', ' ', 'g'));
  n text := btrim(regexp_replace(coalesce(p_nick,''), '\s+', ' ', 'g'));
  r public.posts;
begin
  if p_client is null or char_length(p_client) not between 8 and 64 then raise exception 'bad_client'; end if;
  if p_token is null or char_length(p_token) not between 16 and 128 then raise exception 'bad_token'; end if;
  if char_length(b) = 0 or char_length(b) > 200 or char_length(n) > 12 then raise exception 'too_long'; end if;
  -- 연속 글쓰기 제한: 같은 기기 15초에 1개, 1분에 4개, 전체 1분에 60개
  if exists (select 1 from post_secrets where client_id = p_client and created_at > now() - interval '15 seconds')
     or (select count(*) from post_secrets where client_id = p_client and created_at > now() - interval '1 minute') >= 4
     or (select count(*) from posts where created_at > now() - interval '1 minute') >= 60 then
    raise exception 'too_fast';
  end if;
  -- 간단한 욕설 필터
  if (lower(b) || ' ' || lower(n)) ~ '(씨발|시발|ㅅㅂ|ㅆㅂ|병신|ㅂㅅ|좆|존나|개새|새끼|fuck|shit|bitch|asshole|死ね|クソ|傻逼|操你|他妈)' then
    raise exception 'bad_word';
  end if;
  -- 전화번호처럼 보이는 숫자 가리기
  b := regexp_replace(b, '(\+?\d{2,3})[ .-]?(\d{3,4})[ .-]?(\d{4})', '***-****-****', 'g');
  n := regexp_replace(n, '\d{7,}', '***', 'g');
  insert into posts (show_id, cat, nick, auto_no, body)
    values (p_show, p_cat, n, case when n = '' then coalesce(p_auto,'') else '' end, b) returning * into r;
  insert into post_secrets (post_id, token_hash, client_id) values (r.id, encode(digest(p_token, 'sha256'), 'hex'), p_client);
  return r;
end $$;

create or replace function public.delete_my_post(p_id bigint, p_token text)
returns boolean
language plpgsql security definer set search_path = public, extensions
as $$
begin
  delete from posts p using post_secrets s
   where p.id = p_id and s.post_id = p.id and s.token_hash = encode(digest(coalesce(p_token,''), 'sha256'), 'hex');
  return found;
end $$;

revoke all on function public.add_post(text,text,text,text,text,text,text) from public;
revoke all on function public.delete_my_post(bigint,text) from public;
grant execute on function public.add_post(text,text,text,text,text,text,text) to anon, authenticated;
grant execute on function public.delete_my_post(bigint,text) to anon, authenticated;

alter publication supabase_realtime add table public.posts;
