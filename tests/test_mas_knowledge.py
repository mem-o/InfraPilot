"""Knowledge tests use synthetic text; model doubles do not prove real RAG quality."""
import hashlib
import importlib
import json
from pathlib import Path
import tempfile
import unittest


class PreparationTests(unittest.TestCase):
    def test_preparation_module_exists(self):
        self.assertIsNotNone(importlib.util.find_spec('tools.prepare_mas_models'),
                             'explicit, hash-verified model preparation is required')



class FileIntegrityTests(unittest.TestCase):
    def test_regular_git_blob_and_lfs_hash_are_verified(self):
        from tools.prepare_mas_models import verify_file
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'config.json'
            data = b'{"test":1}'
            path.write_bytes(data)
            sha = hashlib.sha256(data).hexdigest()
            blob = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
            expected = {'name': path.name, 'bytes': len(data), 'git_blob_id': blob,
                        'upstream_lfs_sha256': None, 'local_sha256': sha}
            self.assertEqual(verify_file(path, expected)['sha256'], sha)
            path.write_bytes(b'{"test":2}')
            with self.assertRaises(ValueError):
                verify_file(path, expected)
            expected.update(upstream_lfs_sha256=sha, local_sha256=None)
            with self.assertRaises(ValueError):
                verify_file(path, expected)

    def test_unpinned_lock_and_extra_scripts_are_rejected(self):
        from tools.prepare_mas_models import load_lock, verify_model_directory, PINNED_MODELS
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lock = root / 'lock.json'
            lock.write_text(json.dumps({'models': [{'recommended': True, 'model_id':'attacker/model'}]}))
            with self.assertRaises(ValueError):
                load_lock(lock)
            (root / 'evil.py').write_text('raise SystemExit()')
            with self.assertRaisesRegex(ValueError, 'allowlist'):
                verify_model_directory(root, PINNED_MODELS[0])

class TinyBackend:
    """Deterministic tokenizer/semantic boundary double, not quality evidence."""
    embedding_signature = 'synthetic-embedding-v1'
    reranker_signature = 'synthetic-reranker-v1'
    chunker_signature = 'synthetic-tokenizers-v1'
    max_query_tokens = 96
    passage_tokens = 48
    def count_tokens(self, text):
        return len(text)
    def embed(self, texts, *, query=False):
        import math
        vectors = []
        for text in texts:
            values = [float(text.count(term)) for term in ('排水', '标志', '巡查')]
            values.append(0.1)
            norm = math.sqrt(sum(v*v for v in values))
            vectors.append([v/norm for v in values])
        return vectors
    def rerank(self, query, passages):
        return [3.0 if '排水' in text and '排水' in query else -8.0 for text in passages]


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.backend = TinyBackend()
        self.module = importlib.import_module('services.mas.knowledge')
        self.service = self.module.KnowledgeService(self.root/'index', backend=self.backend)
        self.metadata = dict(document_id='drainage-2021', standard_id='SYNTH-2021',
                             code='SYNTH', edition='2021', title='Synthetic maintenance rules',
                             source_uri='fixture://synthetic', source_kind='text', is_fixture=True)
    def tearDown(self):
        if hasattr(self, 'service'):
            self.service.close()
        self.temp.cleanup()
    def text(self, content, name='source.txt'):
        path = self.root/name
        path.write_text(content, encoding='utf-8')
        return path
    def test_ingest_dedupe_and_atomic_replacement_remove_old_text_and_vectors(self):
        source = self.text('排水沟巡查应清理淤泥。')
        result = self.service.ingest(source, metadata=self.metadata)
        self.assertEqual(result['status'], 'indexed')
        self.assertEqual(self.service.ingest(source, metadata=self.metadata)['status'], 'unchanged')
        self.assertTrue(self.service.search('排水沟如何巡查？', filters={'edition':'2021'}))
        source.write_text('道路标志必须清晰。', encoding='utf-8')
        self.service.ingest(source, metadata=self.metadata)
        rows = self.service.search('排水沟如何巡查？', filters={'edition':'2021'})
        self.assertEqual(rows, [])
        self.assertEqual(len(list((self.root/'index'/'vectors').glob('*.json'))), 1)
    def test_provenance_and_token_coverage_survive_splitting(self):
        content = '排水沟巡查应清理淤泥。'*35
        self.service.ingest(self.text(content), metadata=self.metadata)
        chunks = self.service.document_chunks('drainage-2021')
        self.assertEqual(''.join(row['text'] for row in chunks), content)
        for row in chunks:
            self.assertEqual(content[row['offset_start']:row['offset_end']], row['text'])
            self.assertLessEqual(self.backend.count_tokens(row['text']), self.backend.passage_tokens)
            self.assertEqual(row['hash'], hashlib.sha256(row['text'].encode()).hexdigest())
        found = self.service.search('排水沟如何巡查？', filters={})
        self.assertTrue(found)
        self.assertEqual(found[0]['retrieval_mode'], 'hybrid_reranked')
        for field in ('document_id','standard_id','edition','page','section','text','score','hash','is_fixture'):
            self.assertIn(field, found[0])
    def test_version_filters_conflicts_and_unsupported_questions_abstain(self):
        source = self.text('排水沟巡查应清理淤泥。')
        self.service.ingest(source, metadata=self.metadata)
        self.assertEqual(self.service.search('排水沟如何巡查？', filters={'edition':'2099'}), [])
        self.assertEqual(self.service.search('量子处理器纠错率是多少？', filters={}), [])
        self.service.ingest(source, metadata=dict(self.metadata, document_id='drainage-2022',
                            standard_id='SYNTH-2022',edition='2022'))
        self.assertEqual(self.service.search('排水沟如何巡查？', filters={}), [])
        self.assertEqual(self.service.last_diagnostics['reason'], 'conflicting_editions')
        self.assertTrue(self.service.search('排水沟如何巡查？',filters={'edition':'2021'}))
    def test_long_query_rejected_without_truncation(self):
        with self.assertRaisesRegex(ValueError, 'query.*token'):
            self.service.search('排水'*100, filters={})
    def test_changed_model_rebuilds_saved_documents(self):
        self.service.ingest(self.text('排水沟巡查应清理淤泥。'), metadata=self.metadata)
        old = self.service.document_chunks('drainage-2021')[0]['index_signature']
        self.backend.embedding_signature = 'synthetic-embedding-v2'
        self.service.search('排水沟如何巡查？', filters={})
        new = self.service.document_chunks('drainage-2021')[0]['index_signature']
        self.assertNotEqual(old, new)
        self.assertEqual(len(list((self.root/'index'/'vectors').glob('*.json'))), 1)
    def test_no_model_is_honest_bm25_degradation(self):
        other = self.module.KnowledgeService(self.root/'other-index', model_root=self.root/'absent')
        try:
            other.ingest(self.text('排水沟巡查应清理淤泥。'), metadata=self.metadata)
            result = other.search('排水沟如何巡查？', filters={})
            self.assertTrue(result)
            self.assertEqual(result[0]['retrieval_mode'], 'bm25_only')
            self.assertTrue(other.last_diagnostics['degradation'])
        finally:
            other.close()
    def test_manual_transcription_requires_verified_hashes(self):
        page = dict(page=9, printed_page='3',section='2.1',text='排水沟巡查应清理淤泥。',
                    verified=True, content_kind='normative',verification=dict(reviewer='test',
                    method='visual_against_official_pdf',page_image_sha256='a'*64))
        page['text_sha256'] = hashlib.sha256(page['text'].encode()).hexdigest()
        source = self.text(json.dumps({'schema_version':1,'pages':[page]},ensure_ascii=False),'source.json')
        meta = dict(self.metadata, source_kind='official_pdf_manual_transcription',
                    source_document_hash='b'*64, verified_at='2026-10-14',is_fixture=False)
        self.service.ingest(source, metadata=meta)
        result = self.service.search('排水沟如何巡查？', filters={})[0]
        self.assertEqual(result['page'],9)
        self.assertEqual(result['source_document_hash'],'b'*64)
        self.assertEqual(result['section'],'2.1')
        page['verified'] = False
        source.write_text(json.dumps({'schema_version':1,'pages':[page]}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'verified'):
            self.service.ingest(source, metadata=meta)
        self.assertTrue(self.service.search('排水沟如何巡查？', filters={}))
    def test_empty_scanned_pdf_rejected_without_empty_index(self):
        from pypdf import PdfWriter
        source = self.root/'scan.pdf'
        writer = PdfWriter()
        writer.add_blank_page(width=200,height=200)
        with source.open('wb') as stream:
            writer.write(stream)
        with self.assertRaisesRegex(ValueError,'scanned|empty'):
            self.service.ingest(source, metadata=self.metadata)
        self.assertEqual(self.service.document_chunks('drainage-2021'),[])
    def test_rrf_candidate_limits_and_reranker_top_five(self):
        from services.mas.knowledge import reciprocal_rank_fusion
        merged = reciprocal_rank_fusion(['a','b'],['b','c'])
        self.assertAlmostEqual(merged['b'],1/62+1/61)
        for number in range(25):
            self.service.ingest(self.text(f'排水沟巡查清理淤泥，第{number}段。'),
                metadata=dict(self.metadata,document_id=f'doc-{number}'))
        result = self.service.search('排水沟如何巡查？', filters={},top_k=5)
        self.assertEqual(len(result),5)
        self.assertEqual(len(self.service.last_diagnostics['bm25']),20)
        self.assertEqual(len(self.service.last_diagnostics['dense']),20)
        self.assertLessEqual(len(self.service.last_diagnostics['rerank']),40)

class KnowledgeFailureTests(unittest.TestCase):
    setUp = KnowledgeTests.setUp
    tearDown = KnowledgeTests.tearDown
    text = KnowledgeTests.text
    def test_file_dedupe_uses_content_and_version_not_path_or_id(self):
        path = self.text('排水沟巡查应清理淤泥。')
        self.service.ingest(path, metadata=self.metadata)
        copied = self.text(path.read_text(),'copy.txt')
        result = self.service.ingest(copied,metadata=dict(self.metadata,document_id='duplicate'))
        self.assertEqual(result['status'],'duplicate')
        self.assertEqual(result['document_id'],'drainage-2021')
        self.assertEqual(self.service.document_chunks('duplicate'),[])
    def test_missing_vectors_rebuild_from_saved_text_without_rereading_source(self):
        path = self.text('排水沟巡查应清理淤泥。')
        self.service.ingest(path,metadata=self.metadata)
        path.unlink()
        for vector in (self.root/'index'/'vectors').glob('*.json'):
            vector.unlink()
        result = self.service.search('排水沟如何巡查？',filters={})
        self.assertEqual(result[0]['retrieval_mode'],'hybrid_reranked')
    def test_unverified_real_text_does_not_claim_verified_standard(self):
        with self.assertRaisesRegex(ValueError,'verified'):
            self.service.ingest(self.text('排水沟巡查应清理淤泥。'),
                metadata=dict(self.metadata,is_fixture=False))
    def test_invalid_filters_and_top_k_do_not_widen_scope(self):
        self.service.ingest(self.text('排水沟巡查应清理淤泥。'),metadata=self.metadata)
        with self.assertRaises(ValueError):
            self.service.search('排水沟如何巡查？',filters={'edition':None})
        with self.assertRaises(ValueError):
            self.service.search('排水沟如何巡查？',filters={},top_k=6)
    def test_trace_contains_auditable_candidates_and_final_citations(self):
        self.service.ingest(self.text('排水沟巡查应清理淤泥。'),metadata=self.metadata)
        result = self.service.search('排水沟如何巡查？',filters={})
        trace = self.service.last_diagnostics
        self.assertEqual(trace['filtered_chunk_count'],1)
        self.assertEqual(trace['top5'],[row['chunk_id'] for row in result])
        self.assertIn(result[0]['index_signature'],trace['index_signatures'])
        self.assertEqual(trace['bm25'][0]['page'],result[0]['page'])
    def test_reranker_failure_has_honest_mode(self):
        self.service.ingest(self.text('排水沟巡查应清理淤泥。'),metadata=self.metadata)
        def fail(*args,**kwargs):
            raise self.module.ModelUnavailable('synthetic failure')
        self.backend.rerank = fail
        result = self.service.search('排水沟如何巡查？',filters={})
        self.assertEqual(result[0]['retrieval_mode'],'hybrid_no_reranker')
    def test_context_header_is_repeated_and_offset_is_source_relative(self):
        content = '排水沟每公里巡查一次。'*10
        prefix = '项目：排水沟；单位：公里；周期：每月。\n'
        page = {'page':1,'section':'1','text':content,'context_prefix':prefix}
        path = self.text(json.dumps({'schema_version':1,'pages':[page]}),'table.json')
        self.service.ingest(path,metadata=self.metadata)
        chunks = self.service.document_chunks('drainage-2021')
        self.assertEqual(''.join(chunk['source_text'] for chunk in chunks),content)
        self.assertTrue(all(chunk['text'].startswith(prefix) for chunk in chunks))
        self.assertTrue(all(len(chunk['text'])<=48 for chunk in chunks))
    def test_failed_replacement_leaves_prior_document_usable(self):
        path = self.text('排水沟巡查应清理淤泥。')
        self.service.ingest(path,metadata=self.metadata)
        old = self.service.document_chunks('drainage-2021')
        def invalid(*args,**kwargs):
            return [[float('nan')]]
        self.backend.embed = invalid
        path.write_text('排水沟应更频繁巡查。',encoding='utf-8')
        with self.assertRaises(ValueError):
            self.service.ingest(path,metadata=self.metadata)
        self.assertEqual(self.service.document_chunks('drainage-2021'),old)

class KnowledgeScopeTests(unittest.TestCase):
    setUp = KnowledgeTests.setUp
    tearDown = KnowledgeTests.tearDown
    text = KnowledgeTests.text
    def test_applicability_filters_and_provenance_are_exact(self):
        metadata = dict(self.metadata, effective_date='2021-01-01',
            applicability={'jurisdiction':'CN','asset_type':'road','component_type':'pavement'})
        self.service.ingest(self.text('排水沟巡查应清理淤泥。'),metadata=metadata)
        result = self.service.search('排水沟如何巡查？',filters={'asset_type':'road','jurisdiction':'CN'})
        self.assertTrue(result)
        self.assertEqual(result[0]['effective_date'],'2021-01-01')
        self.assertEqual(result[0]['applicability'],metadata['applicability'])
        self.assertEqual(self.service.search('排水沟如何巡查？',filters={'asset_type':'bridge'}),[])
    def test_query_named_version_cannot_silently_use_another_edition(self):
        self.service.ingest(self.text('排水沟巡查应清理淤泥。'),metadata=self.metadata)
        self.assertEqual(self.service.search('SYNTH-2099排水沟如何巡查？',filters={}),[])
        self.assertEqual(self.service.last_diagnostics['reason'],'query_version_not_available')
    def test_oversize_formula_and_unheaded_table_require_structured_source(self):
        for kind in ('formula','table'):
            page = {'page':1,'section':'1','text':'排水沟每公里巡查一次。'*20,'content_kind':kind}
            path = self.text(json.dumps({'schema_version':1,'pages':[page]}),'source.json')
            with self.assertRaisesRegex(ValueError,'structured|context'):
                self.service.ingest(path,metadata=self.metadata)

class KnowledgeIntegrityTests(unittest.TestCase):
    setUp = KnowledgeTests.setUp
    tearDown = KnowledgeTests.tearDown
    text = KnowledgeTests.text
    def test_source_hash_binds_the_bytes_parsed_even_if_file_changes(self):
        source = self.text('排水沟巡查应清理淤泥。')
        original = source.read_bytes()
        read = self.service._read_pages
        def change_after_parse(*args, **kwargs):
            pages = read(*args, **kwargs)
            source.write_text('道路标志保持清晰。',encoding='utf-8')
            return pages
        self.service._read_pages = change_after_parse
        result = self.service.ingest(source,metadata=self.metadata)
        self.assertEqual(result['source_hash'],hashlib.sha256(original).hexdigest())
    def test_unsupported_existing_schema_is_not_modified(self):
        import sqlite3
        root = self.root/'future-index'
        root.mkdir()
        db = root/'knowledge.sqlite3'
        conn = sqlite3.connect(db)
        conn.execute('CREATE TABLE knowledge_meta (version INTEGER NOT NULL)')
        conn.execute('INSERT INTO knowledge_meta VALUES(999)')
        conn.commit()
        before = conn.execute('SELECT name FROM sqlite_master').fetchall()
        with self.assertRaisesRegex(ValueError,'schema'):
            self.module.KnowledgeService(root,backend=self.backend)
        self.assertEqual(conn.execute('SELECT name FROM sqlite_master').fetchall(),before)
        conn.close()
    def test_long_table_splits_only_between_complete_rows(self):
        prefix = '项目；单位；周期\n'
        rows = ['排水沟；公里；每月。\n']*15
        page = {'page':1,'section':'1','text':''.join(rows),'context_prefix':prefix,'content_kind':'table'}
        source = self.text(json.dumps({'schema_version':1,'pages':[page]}),'table.json')
        self.service.ingest(source,metadata=self.metadata)
        chunks = self.service.document_chunks('drainage-2021')
        self.assertTrue(all(chunk['source_text'].endswith('\n') for chunk in chunks))
        page['text']='排水沟'*40+'\n'
        source.write_text(json.dumps({'schema_version':1,'pages':[page]}),encoding='utf-8')
        with self.assertRaisesRegex(ValueError,'row|structured'):
            self.service.ingest(source,metadata=self.metadata)

class KnowledgeRecoveryTests(unittest.TestCase):
    setUp = KnowledgeTests.setUp
    tearDown = KnowledgeTests.tearDown
    text = KnowledgeTests.text
    def test_transient_embedding_failure_is_retried_from_saved_source(self):
        embed = self.backend.embed
        calls = []
        def fail_once(*args, **kwargs):
            calls.append(1)
            if len(calls)==1:
                raise self.module.ModelUnavailable('temporary resource pressure')
            return embed(*args,**kwargs)
        self.backend.embed = fail_once
        result = self.service.ingest(self.text('排水沟巡查应清理淤泥。'),metadata=self.metadata)
        self.assertFalse(result['dense_indexed'])
        found = self.service.search('排水沟如何巡查？',filters={})
        self.assertEqual(found[0]['retrieval_mode'],'hybrid_reranked')

class ReviewLifecycleRegressionTests(unittest.TestCase):
    setUp = KnowledgeTests.setUp
    tearDown = KnowledgeTests.tearDown
    text = KnowledgeTests.text
    def test_stale_rebuild_cannot_overwrite_metadata_source_or_deletion(self):
        for change in ('metadata','source','delete'):
            with self.subTest(change=change):
                root = self.root/change
                first = self.module.KnowledgeService(root,backend=TinyBackend())
                second = self.module.KnowledgeService(root,backend=TinyBackend())
                source = self.text('排水沟巡查应清理淤泥。',change+'.txt')
                original_meta = dict(self.metadata,applicability={'asset_type':'road'})
                first.ingest(source,metadata=original_meta)
                first.backend.embedding_signature = 'changed-model'
                index = first._index
                def interleave(meta,pages,source_hash,**kwargs):
                    if change == 'metadata':
                        second.ingest(source,metadata=dict(original_meta,applicability={'asset_type':'bridge'}))
                    elif change == 'source':
                        source.write_text('道路标志必须清晰。',encoding='utf-8')
                        second.ingest(source,metadata=original_meta)
                    else:
                        second._conn.execute('DELETE FROM knowledge_documents WHERE id=?',(original_meta['document_id'],))
                    return index(meta,pages,source_hash,**kwargs)
                first._index = interleave
                first.search('排水沟如何巡查？',filters={})
                actual = second.document_chunks(original_meta['document_id'])
                if change == 'metadata':
                    self.assertEqual(actual[0]['applicability'],{'asset_type':'bridge'})
                elif change == 'source':
                    self.assertEqual(actual[0]['text'],'道路标志必须清晰。')
                else:
                    self.assertEqual(actual,[])
                first.close(); second.close()
    def test_concurrent_duplicate_has_one_document_chunks_and_vector(self):
        import threading
        barrier = threading.Barrier(2)
        class BarrierBackend(TinyBackend):
            def embed(self,texts,*,query=False):
                if not query:
                    barrier.wait(timeout=5)
                return super().embed(texts,query=query)
        root = self.root/'concurrent'
        first = self.module.KnowledgeService(root,backend=BarrierBackend())
        second = self.module.KnowledgeService(root,backend=BarrierBackend())
        source = self.text('排水沟巡查应清理淤泥。')
        receipts, errors = [], []
        def run(service,ident):
            try:
                receipts.append(service.ingest(source,metadata=dict(self.metadata,document_id=ident)))
            except Exception as error:
                errors.append(str(error))
        threads = [threading.Thread(target=run,args=(first,'a')),threading.Thread(target=run,args=(second,'b'))]
        for thread in threads:thread.start()
        for thread in threads:thread.join(timeout=10)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(errors,[])
        self.assertEqual(sorted(row['status'] for row in receipts),['duplicate','indexed'])
        self.assertEqual(first._conn.execute('SELECT count(*) FROM knowledge_documents').fetchone()[0],1)
        self.assertEqual(first._conn.execute('SELECT count(*) FROM knowledge_chunks').fetchone()[0],1)
        self.assertEqual(len(list((root/'vectors').glob('*.json'))),1)
        first.close();second.close()
    def test_replacing_existing_id_with_duplicate_removes_stale_record(self):
        source = self.text('排水沟巡查应清理淤泥。')
        self.service.ingest(source,metadata=dict(self.metadata,document_id='a'))
        source.write_text('道路标志必须清晰。',encoding='utf-8')
        self.service.ingest(source,metadata=dict(self.metadata,document_id='b'))
        source.write_text('排水沟巡查应清理淤泥。',encoding='utf-8')
        receipt = self.service.ingest(source,metadata=dict(self.metadata,document_id='b'))
        self.assertEqual(receipt['status'],'duplicate')
        self.assertEqual(receipt['document_id'],'a')
        self.assertEqual(receipt['replaced_document_id'],'b')
        self.assertEqual(self.service.document_chunks('b'),[])
        self.assertEqual(self.service._conn.execute('SELECT count(*) FROM knowledge_documents').fetchone()[0],1)
        self.assertEqual(len(list((self.root/'index'/'vectors').glob('*.json'))),1)
    def test_distinct_provenance_and_edition_are_not_concurrent_duplicates(self):
        source = self.text('排水沟巡查应清理淤泥。')
        for meta in (self.metadata,dict(self.metadata,document_id='other-review',source_uri='fixture://other-review'),
                     dict(self.metadata,document_id='other-edition',edition='2022',standard_id='SYNTH-2022')):
            self.assertEqual(self.service.ingest(source,metadata=meta)['status'],'indexed')
        self.assertEqual(self.service._conn.execute('SELECT count(*) FROM knowledge_documents').fetchone()[0],3)

class ReviewEvidenceRegressionTests(unittest.TestCase):
    setUp = KnowledgeTests.setUp
    tearDown = KnowledgeTests.tearDown
    text = KnowledgeTests.text
    def test_missing_requested_parameter_is_not_supported_by_related_numbers(self):
        self.service.ingest(self.text('排水沟巡查每10米记录一次，超过有效速度范围的数据无效。'),metadata=self.metadata)
        for query in ('排水沟巡查设备校准的最大允许误差是多少？',
                      '排水沟巡查记录的保存年限是多少？',
                      '排水沟巡查设备的基准标尺编码是多少？'):
            with self.subTest(query=query):
                self.assertEqual(self.service.search(query,filters={}),[])
                self.assertEqual(self.service.last_diagnostics['reason'],'missing_requested_evidence')
                self.assertTrue(self.service.last_diagnostics['evidence_rejections'])
    def test_rule_request_must_match_requested_operation(self):
        self.service.ingest(self.text('排水沟巡查每10米记录一次，超过有效速度范围的数据无效。'),metadata=self.metadata)
        for query in ('排水沟巡查设备故障时是否必须报废？',
                      '排水沟巡查缺失数据能否用插值代替？',
                      '排水沟巡查数据能否人工补录？'):
            with self.subTest(query=query):
                self.assertEqual(self.service.search(query,filters={}),[])
    def test_supported_parameter_and_rule_are_still_retrievable(self):
        source = self.text('排水沟巡查仪器每12个月校准一次，允许误差为0.2毫米。\n'
                           '排水沟巡查记录应保存5年。\n排水沟巡查缺失数据不得采用插值代替。')
        self.service.ingest(source,metadata=self.metadata)
        for query in ('排水沟巡查仪器校准的允许误差是多少？',
                      '排水沟巡查记录的保存年限是多少？',
                      '排水沟巡查缺失数据能否用插值代替？'):
            with self.subTest(query=query):
                self.assertTrue(self.service.search(query,filters={}))
    def test_attribute_number_must_be_in_local_clause_not_elsewhere(self):
        self.service.ingest(self.text('排水沟巡查每10米记录一次。设备测量误差需要控制。'),metadata=self.metadata)
        self.assertEqual(self.service.search('排水沟巡查设备测量误差是多少？',filters={}),[])
    def test_merge_failure_preserves_old_document_and_vectors(self):
        import sqlite3
        source = self.text('排水沟巡查应清理淤泥。')
        self.service.ingest(source,metadata=dict(self.metadata,document_id='a'))
        source.write_text('道路标志必须清晰。',encoding='utf-8')
        self.service.ingest(source,metadata=dict(self.metadata,document_id='b'))
        before = self.service.document_chunks('b')
        vectors = set((self.root/'index'/'vectors').glob('*.json'))
        self.service._conn.execute("CREATE TRIGGER refuse_merge BEFORE DELETE ON knowledge_documents WHEN OLD.id='b' BEGIN SELECT RAISE(ABORT,'synthetic abort'); END")
        source.write_text('排水沟巡查应清理淤泥。',encoding='utf-8')
        with self.assertRaises(sqlite3.IntegrityError):
            self.service.ingest(source,metadata=dict(self.metadata,document_id='b'))
        self.assertEqual(self.service.document_chunks('b'),before)
        self.assertEqual(set((self.root/'index'/'vectors').glob('*.json')),vectors)

class ReviewEvidenceBoundaryTests(unittest.TestCase):
    setUp = KnowledgeTests.setUp
    tearDown = KnowledgeTests.tearDown
    text = KnowledgeTests.text
    def test_unknown_property_without_possessive_particle_fails_closed(self):
        self.service.ingest(self.text('排水沟巡查每10米记录一次。'),metadata=self.metadata)
        self.assertEqual(self.service.search('排水沟巡查设备通信协议是什么？',filters={}),[])
    def test_related_numeric_value_in_adjacent_clause_is_not_tolerance(self):
        self.service.ingest(self.text('排水沟仪器每12个月校准一次，测量误差需要控制。'),metadata=self.metadata)
        self.assertEqual(self.service.search('排水沟仪器校准的测量误差是多少？',filters={}),[])
    def test_speed_range_rule_does_not_provide_a_speed_limit_value(self):
        self.service.ingest(self.text('排水沟巡查每10米记录一次。超出有效速度范围的数据无效。'),metadata=self.metadata)
        self.assertEqual(self.service.search('排水沟巡查设备最大有效速度是多少？',filters={}),[])

class ReviewEvidenceGrammarTests(unittest.TestCase):
    setUp = KnowledgeTests.setUp
    tearDown = KnowledgeTests.tearDown
    text = KnowledgeTests.text
    def test_known_and_unknown_compound_properties_cannot_hide_missing_one(self):
        self.service.ingest(self.text('排水沟仪器允许误差为0.2毫米，校准周期为12个月。'),metadata=self.metadata)
        self.assertEqual(self.service.search('排水沟仪器的允许误差和通信协议是什么？',filters={}),[])
    def test_numeric_range_and_weight_allow_explicit_equation_evidence(self):
        self.service.ingest(self.text('排水沟巡查评分：0≤评分≤100。评分计算时，损坏权重=0.6。'),metadata=self.metadata)
        self.assertTrue(self.service.search('排水沟巡查评分的范围是什么？',filters={}))
        self.assertTrue(self.service.search('排水沟巡查损坏权重是多少？',filters={}))
        result = self.service.search('排水沟巡查损坏权重是多少？',filters={})
        self.assertEqual(result[0]['evidence_check']['status'],'requested_properties_present')
        self.assertIn('weight',result[0]['evidence_check']['properties'])

class ReviewDimensionalEvidenceTests(unittest.TestCase):
    setUp = KnowledgeTests.setUp
    tearDown = KnowledgeTests.tearDown
    text = KnowledgeTests.text
    def test_area_length_conversion_is_a_width_witness_only_with_units(self):
        for text, expected in (
                ('排水沟带状破损计量单位为m²，面积按长度×0.3m计算。',True),
                ('排水沟带状破损计量单位为m²，计算系数为长度×0.3。',False),
                ('排水沟带状破损计量单位为m³，体积按长度×0.3m计算。',False)):
            with self.subTest(text=text):
                self.service.ingest(self.text(text),metadata=self.metadata)
                result = self.service.search('排水沟带状破损的影响宽度是多少？',filters={})
                self.assertEqual(bool(result),expected)

class ReviewRoundTwoTests(unittest.TestCase):
    setUp = KnowledgeTests.setUp
    tearDown = KnowledgeTests.tearDown
    text = KnowledgeTests.text
    def test_clause_number_is_not_an_acceleration_limit_and_speed_is_distinct(self):
        self.service.ingest(self.text('排水沟巡查要求：3 超出设备有效速度或有效加速度范围的数据应为无效数据。'),metadata=self.metadata)
        self.assertEqual(self.service.search('排水沟设备的有效加速度上限是多少？',filters={}),[])
        self.service.ingest(self.text('排水沟设备有效速度上限为12m/s。'),metadata=self.metadata)
        self.assertEqual(self.service.search('排水沟设备有效加速度上限是多少？',filters={}),[])
        self.service.ingest(self.text('排水沟设备有效加速度上限为2m/s²。'),metadata=self.metadata)
        self.assertTrue(self.service.search('排水沟设备有效加速度上限是多少？',filters={}))
    def test_unparsed_operation_cannot_hide_behind_decimal_or_area_topic(self):
        self.service.ingest(self.text('排水沟巡查评分结果应保留两位小数。'),metadata=self.metadata)
        self.assertEqual(self.service.search('排水沟评分保留两位小数，末尾数字能否直接舍去而不进位？',filters={}),[])
        self.service.ingest(self.text('排水沟损坏按长度×0.3m换算面积，人工权重为0.6。'),metadata=self.metadata)
        self.assertEqual(self.service.search('排水沟损坏计算面积时，取样点应如何随机抽选？',filters={}),[])
        self.assertEqual(self.service.search('排水沟损坏计算面积时，怎样进行分层加密布点？',filters={}),[])
    def test_literal_operation_with_explicit_source_rule_can_be_supported(self):
        self.service.ingest(self.text('排水沟巡查取样点应随机抽选。'),metadata=self.metadata)
        self.assertTrue(self.service.search('排水沟巡查取样点应如何随机抽选？',filters={}))
        self.service.ingest(self.text('排水沟评分多余数字应直接舍去而不进位，结果保留两位小数。'),metadata=self.metadata)
        self.assertTrue(self.service.search('排水沟评分末尾数字能否直接舍去而不进位？',filters={}))
    def test_severity_modifiers_share_weight_property_without_inventing_attributes(self):
        self.service.ingest(self.text('排水沟损坏人工权重：轻，0.6；中，0.8；重，1.0。'),metadata=self.metadata)
        rows = self.service.search('排水沟损坏的轻度、重度权重分别是多少？',filters={})
        self.assertTrue(rows)
        self.assertFalse(any(item['name']=='literal_property:轻度' for item in self.service.last_diagnostics['requested_evidence']))
        self.assertEqual(self.service.search('排水沟损坏的极重度权重是多少？',filters={}),[])
    def test_candidate_api_is_transparent_and_does_not_claim_answer_evidence(self):
        self.service.ingest(self.text('排水沟巡查每10米记录一次。'),metadata=self.metadata)
        query = '排水沟巡查设备校准误差是多少？'
        self.assertEqual(self.service.search(query,filters={}),[])
        rows = self.service.lookup_candidates(query,filters={})
        self.assertTrue(rows)
        self.assertTrue(all(row['evidence_check']['status']=='candidate_only' for row in rows))
        self.assertEqual(self.service.last_diagnostics['result_contract'],'relevance_candidates_only')

class ReviewBoundedContractTests(unittest.TestCase):
    setUp = KnowledgeTests.setUp
    tearDown = KnowledgeTests.tearDown
    text = KnowledgeTests.text
    def test_quantity_must_be_bound_after_property_not_a_preceding_item_number(self):
        self.service.ingest(self.text('排水沟条目3厚度尚无明确规定。'),metadata=self.metadata)
        self.assertEqual(self.service.search('排水沟的厚度是多少？',filters={}),[])
        self.service.ingest(self.text('排水沟厚度为3厘米。'),metadata=self.metadata)
        self.assertTrue(self.service.search('排水沟的厚度是多少？',filters={}))
    def test_unrecognized_modal_tail_cannot_pass_as_general_topic(self):
        self.service.ingest(self.text('排水沟巡查每10米记录一次。'),metadata=self.metadata)
        self.assertEqual(self.service.search('排水沟巡查还要采用自动闭环布点吗？',filters={}),[])
    def test_repeated_counting_rule_and_partition_have_bounded_source_witnesses(self):
        self.service.ingest(self.text('排水沟同一位置的多类损坏按权重最大者计量，不重复计算。'),metadata=self.metadata)
        self.assertTrue(self.service.search('排水沟同一位置还要重复计算损坏吗？',filters={}))
        self.service.ingest(self.text('排水沟巡查应分别调查上行和下行。'),metadata=self.metadata)
        self.assertTrue(self.service.search('排水沟巡查是否需要区分上行和下行？',filters={}))

class ReviewRequestCoverageTests(unittest.TestCase):
    setUp = KnowledgeTests.setUp
    tearDown = KnowledgeTests.tearDown
    text = KnowledgeTests.text
    def test_unrecognized_numeric_fact_request_fails_closed(self):
        self.service.ingest(self.text('排水沟巡查每10米记录一次。'),metadata=self.metadata)
        self.assertEqual(self.service.search('排水沟巡查最大数据吞吐量多少？',filters={}),[])
        self.assertTrue(self.service.last_diagnostics['request_coverage']['uncovered'])
    def test_bounded_length_size_and_grade_values_have_source_witnesses(self):
        for text,query in (
            ('排水沟基本巡查单元长度为500m。','排水沟巡查单元通常多长？'),
            ('排水沟巡查网格大小为0.5m×0.5m。','排水沟巡查网格多大？'),
            ('排水沟评分等级：优应为评分≥90。','排水沟评分达到多少可评为优？')):
            self.service.ingest(self.text(text),metadata=self.metadata)
            rows=self.service.search(query,filters={})
            self.assertTrue(rows)
            self.assertTrue(rows[0]['evidence_check']['source_witnesses'])

class EscalatedStructuralEvidenceTests(unittest.TestCase):
    """RV-006/007/008: source/request structure, without score or Q/A exceptions."""
    def test_preposed_typed_quantities_bind_to_their_physical_property(self):
        from services.mas.knowledge import requested_evidence, missing_evidence, source_witnesses
        for query, text in (
            ('基本巡查单元通常多长？', '应以250米渠段长度为基本巡查单元。'),
            ('沟槽的宽度是多少？', '应取0.4m沟槽宽度。'),
            ('衬层的厚度是多少？', '采用20毫米衬层厚度。'),
            ('基本巡查单元通常多长？', '基本巡查单元长度为250米。')):
            with self.subTest(query=query, text=text):
                requests = requested_evidence(query)
                self.assertEqual(missing_evidence(requests, text), [])
                self.assertTrue(source_witnesses(requests, text))

    def test_preposed_number_requires_a_bound_compatible_unit_not_a_reference(self):
        from services.mas.knowledge import requested_evidence, missing_evidence
        requests = requested_evidence('衬层的厚度是多少？')
        for text in ('3 衬层厚度尚无规定。', '第3条衬层厚度尚无规定。',
                     '型号R20衬层厚度尚无规定。', '型号R20mm衬层厚度尚无规定。',
                     '采用20kg衬层厚度。', '采用20m²衬层厚度。',
                     '以20米渠段为调查单元，衬层厚度尚无规定。',
                     '以20米渠段的衬层厚度作为调查指标。',
                     '长度为20米而衬层厚度未规定。'):
            with self.subTest(text=text):
                self.assertTrue(missing_evidence(requests, text))

    def test_independently_predicated_requests_do_not_swallow_each_other(self):
        from services.mas.knowledge import requested_evidence, missing_evidence
        source = '面积按长度×0.3m换算，人工权重为0.7，自动检测换算系数为1.8。'
        for query in (
            '长度如何换算面积、权重是多少？自动检测换算系数又是多少？',
            '长度怎样换算面积和权重是多少？自动检测换算系数也是多少？',
            '权重是多少及长度如何换算面积？自动检测换算系数则是多少？'):
            with self.subTest(query=query):
                requests = requested_evidence(query)
                self.assertEqual(missing_evidence(requests, source), [])
                self.assertEqual([r['target'] for r in requests if r.get('kind')=='operation'], ['换算面积'])
                self.assertFalse(any(r['name'].startswith('literal_property:') for r in requests))

    def test_conjunctive_request_split_preserves_missing_and_unknown_requests(self):
        from services.mas.knowledge import requested_evidence, missing_evidence
        source = '面积按长度×0.3m换算。'
        for query, missing_name in (
            ('长度如何换算面积、权重是多少？', 'weight'),
            ('长度如何换算面积、通信协议是什么？', 'literal_property:通信协议'),
            ('长度如何换算面积、取样点如何随机抽选？', 'operation:literal'),
            ('换算系数修正规则又是什么？', 'literal_property:换算系数修正规则又')):
            with self.subTest(query=query):
                missing = missing_evidence(requested_evidence(query), source)
                self.assertIn(missing_name, [item['property'] for item in missing])

    def test_property_spans_precede_degree_suffix_classification(self):
        from services.mas.knowledge import requested_evidence, missing_evidence
        for query, source in (
            ('缺损的影响宽度和权重是多少？', '计量单位m²，面积按长度×0.4m计算，权重为0.7。'),
            ('构件的设计厚度和权重是多少？', '设计厚度为20mm，权重为0.7。'),
            ('仪器的工作温度和权重是多少？', '工作温度为20℃，权重为0.7。'),
            ('仪器的测量精度和权重是多少？', '测量精度为0.2mm，权重为0.7。')):
            with self.subTest(query=query):
                requests = requested_evidence(query)
                self.assertFalse(any(r.get('kind')=='category' for r in requests))
                self.assertEqual(missing_evidence(requests, source), [])

    def test_unknown_degree_does_not_become_known_when_property_span_is_present(self):
        from services.mas.knowledge import requested_evidence, missing_evidence
        source = '计量单位m²，面积按长度×0.4m计算。人工权重：轻，0.6；重，1.0。'
        requests = requested_evidence('缺损的轻度、重度权重和影响宽度是多少？')
        self.assertEqual(missing_evidence(requests, source), [])
        requests = requested_evidence('缺损的极重度权重和影响宽度是多少？')
        self.assertTrue(missing_evidence(requests, source))
