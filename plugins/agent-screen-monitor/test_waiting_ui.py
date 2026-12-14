import unittest
from unittest.mock import patch
from watchers.base import AgentState
import ui

class WaitingUITests(unittest.TestCase):
    def test_waiting_sources_share_panel(self):
        for host in ('CODEX','CLAUDE','AGI4US'):
            waiting=AgentState(host,state='waiting',detail='等:输入')
            for override in (False,True):
                with patch.object(ui,'_approval_screen',wraps=ui._approval_screen) as panel:
                    image=ui.render([] if override else [waiting],override=waiting if override else None)
                    self.assertEqual(panel.call_count,1)
                    self.assertEqual(image.getpixel((0,0)),ui.APPR_BG)
    def test_waiting_priority_and_recovery(self):
        waiting=AgentState('CODEX',state='waiting')
        running=AgentState('AGI4US',state='running')
        self.assertEqual(ui.render([running,waiting]).getpixel((0,0)),ui.APPR_BG)
        self.assertEqual(ui.render([running]).getpixel((0,0)),ui.BG)
    def test_ui_changes_invalidate_version(self):
        import lifecycle,tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'watchers').mkdir()
            (root/'ui.py').write_text('old')
            old=lifecycle.code_version(root)
            (root/'ui.py').write_text('new')
            self.assertNotEqual(old,lifecycle.code_version(root))

if __name__=='__main__': unittest.main()
