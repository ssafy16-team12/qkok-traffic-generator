-- bootstrap.sql과 takes.sql을 적용한 격리된 qkok_demo에서 소유자가 한 번 실행한다.
BEGIN;
DO $$
BEGIN
    IF current_database() <> 'qkok_demo' OR current_user = 'qkok_seed'
       OR NOT EXISTS (SELECT 1 FROM qkok_rehearsal.marker WHERE id) THEN
        RAISE EXCEPTION '격리된 시연 DB와 관리자 역할을 확인하세요';
    END IF;
END $$;

-- 기존 seed 역할에 추가하는 읽기 권한. 본문, 접수 ID, 알림 payload는 필요 없다.
GRANT SELECT (chat_room_id, chat_seq, user_id) ON public.chat_messages TO qkok_seed;
GRANT SELECT (chat_room_id, last_stream_id) ON public.room_cursor TO qkok_seed;
GRANT SELECT (giveaway_id, user_id, seq) ON public.giveaway_entries TO qkok_seed;
GRANT SELECT (id, giveaway_id, user_id, win_rank, status) ON public.giveaway_winners TO qkok_seed;
COMMIT;
