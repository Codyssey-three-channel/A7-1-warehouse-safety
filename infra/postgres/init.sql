-- PostgreSQL 16 초기 역할 (06_database_architecture.md 기준). DB를 처음 만들 때 한 번만 실행된다.
-- 비밀번호는 docker-compose의 환경 변수에서 읽는다. 나중에 바꾸려면 ALTER ROLE을 직접 실행한다.
\set ON_ERROR_STOP on
\getenv app_password POSTGRES_APP_PASSWORD
\getenv llm_ro_password POSTGRES_LLM_RO_PASSWORD

CREATE ROLE app_rw LOGIN PASSWORD :'app_password';
CREATE ROLE llm_ro LOGIN PASSWORD :'llm_ro_password';

ALTER ROLE llm_ro SET default_transaction_read_only = on;
ALTER ROLE llm_ro SET statement_timeout = '3000ms';

-- 표가 만들어진 뒤의 권한은 post_migrate_hardening.sql이 준다. 운영 구성에서는 db-hardening이 자동으로 실행한다.
