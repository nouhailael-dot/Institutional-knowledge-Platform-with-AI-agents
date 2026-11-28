-- Rollback of migration 830: recreates strategic_document, strategic_entity and
-- actor_strategic_connection_check exactly as they were on Supabase on 27 Nov 2026 after 820
-- (pg_dump --schema-only of the live database, grants included), the link validator as it was,
-- the two endpoint checks on entity_edge and the "connected_to_um6p_ocp" link type. The tables
-- were empty, so no rows come back. Afterwards:
-- DELETE FROM architecture_v2_migration_ledger WHERE migration_id = '830';
-- Deploy the code from before 830 again, too.

BEGIN;

--
-- PostgreSQL database dump
--

-- Dumped from database version 17.6
-- Dumped by pg_dump version 17.5

--
-- Name: actor_strategic_connection_check; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.actor_strategic_connection_check (
    connection_check_id uuid DEFAULT gen_random_uuid() NOT NULL,
    actor_id uuid NOT NULL,
    topic_id uuid,
    layer smallint NOT NULL,
    state text NOT NULL,
    strategic_entity_id uuid,
    connection_kind text,
    source_id uuid,
    fetched_document_ids uuid[] DEFAULT '{}'::uuid[] NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT actor_strategic_connection_check_check CHECK ((((state = 'found'::text) AND (strategic_entity_id IS NOT NULL) AND (source_id IS NOT NULL) AND (NULLIF(btrim(connection_kind), ''::text) IS NOT NULL)) OR ((state <> 'found'::text) AND (strategic_entity_id IS NULL) AND (connection_kind IS NULL)))),
    CONSTRAINT actor_strategic_connection_check_layer_check CHECK ((layer = ANY (ARRAY[1, 2, 3]))),
    CONSTRAINT actor_strategic_connection_check_state_check CHECK ((state = ANY (ARRAY['found'::text, 'not_found_so_far'::text, 'not_yet_checked'::text])))
);

--
-- Name: strategic_document; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.strategic_document (
    document_id uuid NOT NULL,
    title character varying(500) NOT NULL,
    source_organization character varying(60),
    document_type character varying(60),
    upload_date date,
    full_text text,
    extracted_themes character varying(200)[],
    storage_uri character varying(500),
    source_id uuid,
    created_at timestamp without time zone DEFAULT now() NOT NULL
);

--
-- Name: strategic_entity; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.strategic_entity (
    strategic_entity_id uuid DEFAULT gen_random_uuid() NOT NULL,
    canonical_name text NOT NULL,
    alternate_names text[] DEFAULT '{}'::text[] NOT NULL,
    parent_strategic_entity_id uuid,
    entity_group text NOT NULL,
    source_id uuid NOT NULL,
    active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT strategic_entity_entity_group_check CHECK ((entity_group = ANY (ARRAY['OCP'::text, 'UM6P'::text, 'INNOVX'::text])))
);

--
-- Name: actor_strategic_connection_check actor_strategic_connection_check_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.actor_strategic_connection_check
    ADD CONSTRAINT actor_strategic_connection_check_pkey PRIMARY KEY (connection_check_id);

--
-- Name: strategic_document strategic_document_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.strategic_document
    ADD CONSTRAINT strategic_document_pkey PRIMARY KEY (document_id);

--
-- Name: strategic_entity strategic_entity_canonical_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.strategic_entity
    ADD CONSTRAINT strategic_entity_canonical_name_key UNIQUE (canonical_name);

--
-- Name: strategic_entity strategic_entity_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.strategic_entity
    ADD CONSTRAINT strategic_entity_pkey PRIMARY KEY (strategic_entity_id);

--
-- Name: actor_strategic_connection_check actor_strategic_connection_check_append_only; Type: TRIGGER; Schema: public; Owner: -
--

CREATE TRIGGER actor_strategic_connection_check_append_only BEFORE DELETE OR UPDATE ON public.actor_strategic_connection_check FOR EACH ROW EXECUTE FUNCTION public.ghus_reject_mutation();

--
-- Name: actor_strategic_connection_check actor_strategic_connection_check_actor_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.actor_strategic_connection_check
    ADD CONSTRAINT actor_strategic_connection_check_actor_id_fkey FOREIGN KEY (actor_id) REFERENCES public.actor(actor_id);

--
-- Name: actor_strategic_connection_check actor_strategic_connection_check_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.actor_strategic_connection_check
    ADD CONSTRAINT actor_strategic_connection_check_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.source(source_id);

--
-- Name: actor_strategic_connection_check actor_strategic_connection_check_strategic_entity_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.actor_strategic_connection_check
    ADD CONSTRAINT actor_strategic_connection_check_strategic_entity_id_fkey FOREIGN KEY (strategic_entity_id) REFERENCES public.strategic_entity(strategic_entity_id);

--
-- Name: actor_strategic_connection_check actor_strategic_connection_check_topic_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.actor_strategic_connection_check
    ADD CONSTRAINT actor_strategic_connection_check_topic_id_fkey FOREIGN KEY (topic_id) REFERENCES public.sector(sector_id);

--
-- Name: strategic_document strategic_document_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.strategic_document
    ADD CONSTRAINT strategic_document_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.source(source_id);

--
-- Name: strategic_entity strategic_entity_parent_strategic_entity_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.strategic_entity
    ADD CONSTRAINT strategic_entity_parent_strategic_entity_id_fkey FOREIGN KEY (parent_strategic_entity_id) REFERENCES public.strategic_entity(strategic_entity_id);

--
-- Name: strategic_entity strategic_entity_source_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.strategic_entity
    ADD CONSTRAINT strategic_entity_source_id_fkey FOREIGN KEY (source_id) REFERENCES public.source(source_id);

--
-- Name: actor_strategic_connection_check; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.actor_strategic_connection_check ENABLE ROW LEVEL SECURITY;

--
-- Name: strategic_document; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.strategic_document ENABLE ROW LEVEL SECURITY;

--
-- Name: strategic_entity; Type: ROW SECURITY; Schema: public; Owner: -
--

ALTER TABLE public.strategic_entity ENABLE ROW LEVEL SECURITY;

--
-- Name: TABLE actor_strategic_connection_check; Type: ACL; Schema: public; Owner: -
--

GRANT ALL ON TABLE public.actor_strategic_connection_check TO anon;
GRANT ALL ON TABLE public.actor_strategic_connection_check TO authenticated;
GRANT ALL ON TABLE public.actor_strategic_connection_check TO service_role;

--
-- Name: TABLE strategic_document; Type: ACL; Schema: public; Owner: -
--

GRANT ALL ON TABLE public.strategic_document TO anon;
GRANT ALL ON TABLE public.strategic_document TO authenticated;
GRANT ALL ON TABLE public.strategic_document TO service_role;

--
-- Name: TABLE strategic_entity; Type: ACL; Schema: public; Owner: -
--

GRANT ALL ON TABLE public.strategic_entity TO anon;
GRANT ALL ON TABLE public.strategic_entity TO authenticated;
GRANT ALL ON TABLE public.strategic_entity TO service_role;

--
-- PostgreSQL database dump complete
--

CREATE OR REPLACE FUNCTION public.ghus_validate_entity_edge()
 RETURNS trigger
 LANGUAGE plpgsql
AS $function$
DECLARE
    allowed_subjects text[];
    allowed_objects text[];
    endpoint_exists boolean;
BEGIN
    SELECT subject_types,object_types INTO allowed_subjects,allowed_objects
    FROM entity_edge_type_definition
    WHERE relationship_type=NEW.relationship_type;
    IF allowed_subjects IS NULL
       OR NOT NEW.subject_type=ANY(allowed_subjects)
       OR NOT NEW.object_type=ANY(allowed_objects) THEN
        RAISE EXCEPTION 'invalid endpoint pair % -> % for %',
            NEW.subject_type,NEW.object_type,NEW.relationship_type;
    END IF;

    IF NEW.subject_type='actor' THEN
        SELECT EXISTS(SELECT 1 FROM actor WHERE actor_id=NEW.subject_id) INTO endpoint_exists;
    ELSIF NEW.subject_type='person' THEN
        SELECT EXISTS(SELECT 1 FROM person WHERE person_id=NEW.subject_id) INTO endpoint_exists;
    ELSIF NEW.subject_type='event' THEN
        SELECT EXISTS(SELECT 1 FROM event WHERE event_id=NEW.subject_id) INTO endpoint_exists;
    ELSE
        SELECT EXISTS(SELECT 1 FROM strategic_entity WHERE strategic_entity_id=NEW.subject_id) INTO endpoint_exists;
    END IF;
    IF NOT endpoint_exists THEN
        RAISE EXCEPTION 'missing % subject endpoint %',NEW.subject_type,NEW.subject_id;
    END IF;

    IF NEW.object_type='actor' THEN
        SELECT EXISTS(SELECT 1 FROM actor WHERE actor_id=NEW.object_id) INTO endpoint_exists;
    ELSIF NEW.object_type='person' THEN
        SELECT EXISTS(SELECT 1 FROM person WHERE person_id=NEW.object_id) INTO endpoint_exists;
    ELSIF NEW.object_type='event' THEN
        SELECT EXISTS(SELECT 1 FROM event WHERE event_id=NEW.object_id) INTO endpoint_exists;
    ELSE
        SELECT EXISTS(SELECT 1 FROM strategic_entity WHERE strategic_entity_id=NEW.object_id) INTO endpoint_exists;
    END IF;
    IF NOT endpoint_exists THEN
        RAISE EXCEPTION 'missing % object endpoint %',NEW.object_type,NEW.object_id;
    END IF;
    RETURN NEW;
END $function$;

ALTER TABLE public.entity_edge DROP CONSTRAINT entity_edge_object_type_check;
ALTER TABLE public.entity_edge ADD CONSTRAINT entity_edge_object_type_check CHECK ((object_type = ANY (ARRAY['actor'::text, 'person'::text, 'event'::text, 'strategic_entity'::text])));
ALTER TABLE public.entity_edge DROP CONSTRAINT entity_edge_subject_type_check;
ALTER TABLE public.entity_edge ADD CONSTRAINT entity_edge_subject_type_check CHECK ((subject_type = ANY (ARRAY['actor'::text, 'person'::text, 'event'::text, 'strategic_entity'::text])));

INSERT INTO public.entity_edge_type_definition (relationship_type, subject_types, object_types,
    establishes_actor_family, definition)
VALUES ('connected_to_um6p_ocp', ARRAY['actor', 'person', 'event']::text[], ARRAY['strategic_entity']::text[], false, 'Sourced connection to an allowlisted UM6P/OCP/INNOVX entity.');

NOTIFY pgrst, 'reload schema';

COMMIT;
