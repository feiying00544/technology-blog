"""Pure validation checks for the Windows producer runner."""
from pathlib import Path
import sys
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
from storage import ordinary_job


class JobTests(unittest.TestCase):
    def test_rejects_nonabsolute_or_invalid_commands_before_launch(self):
        for args, cwd in (([], r"F:\code\go-tool"), (["cmd.exe"], r"F:\code\go-tool"),
                          ([r"F:\tool.exe", "\0"], r"F:\code\go-tool"),
                          ([r"F:\tool.exe"], "relative")):
            with self.subTest(args=args, cwd=cwd), self.assertRaises(ValueError):
                ordinary_job.run(args, cwd)

    def test_wait_limit_is_finite_and_explicit(self):
        for value in (1, 60, 86400):
            ordinary_job.validate([r"F:\tool.exe"], r"F:\code\go-tool", value)
        for value in (0, -1, 86401, True, 1.5):
            with self.subTest(wait=value), self.assertRaises(ValueError):
                ordinary_job.validate([r"F:\tool.exe"], r"F:\code\go-tool", value)

    def kernel(self):
        kernel = mock.Mock()
        kernel.CreateJobObjectW.return_value = 11
        kernel.SetInformationJobObject.return_value = True
        kernel.WaitForSingleObject.return_value = 0
        kernel.TerminateProcess.return_value = True
        kernel.CloseHandle.return_value = True

        def create(*args):
            info = args[9]._obj
            info.process, info.thread, info.pid, info.tid = 12, 13, 14, 15
            return True

        kernel.CreateProcessW.side_effect = create
        return kernel

    def test_failed_assignment_never_resumes_suspended_producer(self):
        kernel = self.kernel()
        kernel.AssignProcessToJobObject.return_value = False
        with mock.patch.object(ordinary_job.ctypes, "WinDLL", return_value=kernel):
            with self.assertRaises(OSError):
                ordinary_job.run([r"F:\tool.exe"], r"F:\code\go-tool")
        kernel.ResumeThread.assert_not_called()
        kernel.TerminateProcess.assert_called_once_with(12, 1)

    def test_live_descendant_is_never_terminated(self):
        kernel = self.kernel()
        kernel.AssignProcessToJobObject.return_value = True
        kernel.ResumeThread.return_value = 1
        kernel.GetExitCodeProcess.return_value = True

        def accounting(*args):
            args[2]._obj.active = 1
            return True

        kernel.QueryInformationJobObject.side_effect = accounting
        with mock.patch.object(ordinary_job.ctypes, "WinDLL", return_value=kernel):
            with self.assertRaises(ordinary_job.ProducerIncomplete):
                ordinary_job.run([r"F:\tool.exe"], r"F:\code\go-tool")
        kernel.TerminateProcess.assert_not_called()

    def test_timeout_uses_requested_limit_without_termination(self):
        kernel = self.kernel()
        kernel.AssignProcessToJobObject.return_value = True
        kernel.ResumeThread.return_value = 1
        kernel.WaitForSingleObject.return_value = 258
        with mock.patch.object(ordinary_job.ctypes, "WinDLL", return_value=kernel):
            with self.assertRaises(ordinary_job.ProducerIncomplete):
                ordinary_job.run([r"F:\tool.exe"], r"F:\code\go-tool", 3600)
        kernel.WaitForSingleObject.assert_called_once_with(12, 3600000)
        kernel.TerminateProcess.assert_not_called()


if __name__ == "__main__":
    unittest.main()
