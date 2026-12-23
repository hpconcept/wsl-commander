import os
import unittest
from unittest.mock import patch

from PyQt6.QtWidgets import QApplication

from app.models.container_create import ContainerCreateSpec
from app.pages.container_create_page import ContainerCreatePage
from app.services.tasks import TaskGroup
from app.workers.container_worker import CreateContainerWorker, ListImagesWorker
from app.workers.docker_hub_worker import DockerHubWorker


class ContainerCreateSpecTests(unittest.TestCase):
    def test_run_and_create_arguments(self):
        spec = ContainerCreateSpec(
            " nginx:latest ",
            "web",
            ports=["8080:80", "53:53/udp"],
            volumes=["data:/var/lib/data"],
            environment=["KEY=hello=world"],
        )
        self.assertEqual(
            spec.arguments(),
            [
                "run",
                "--detach",
                "--name",
                "web",
                "--publish",
                "8080:80",
                "--publish",
                "53:53/udp",
                "--volume",
                "data:/var/lib/data",
                "--env",
                "KEY=hello=world",
                "nginx:latest",
            ],
        )
        self.assertEqual(
            ContainerCreateSpec("alpine", start=False).arguments(), ["create", "alpine"]
        )

    def test_invalid_values_are_rejected(self):
        for spec in (
            ContainerCreateSpec(""),
            ContainerCreateSpec("-bad"),
            ContainerCreateSpec("nginx", name="bad name"),
            ContainerCreateSpec("nginx", ports=["0:80"]),
            ContainerCreateSpec("nginx", ports=["8080:99999"]),
            ContainerCreateSpec("nginx", environment=["BAD KEY=secret"]),
        ):
            with self.subTest(spec=spec), self.assertRaises(ValueError):
                spec.arguments()


class WorkerTests(unittest.TestCase):
    def test_local_images(self):
        worker = ListImagesWorker()
        images = []
        worker.result.connect(images.append)
        with patch(
            "app.workers.container_worker._run_wslc",
            return_value=(
                0,
                '[{"Repository":"nginx","Tag":"latest"},'
                '{"Repository":"<none>","Tag":"<none>"}]',
                "",
            ),
        ):
            worker.run()
        self.assertEqual(images, [["nginx:latest"]])

    def test_creation_never_echoes_secret_on_failure(self):
        worker = CreateContainerWorker(
            ContainerCreateSpec("nginx", environment=["PASS=secret"])
        )
        results = []
        worker.done.connect(lambda ok, msg: results.append((ok, msg)))
        with patch(
            "app.workers.container_worker._run_wslc",
            return_value=(
                1,
                "",
                "error in --env PASS=secret",
            ),
        ):
            worker.run()
        self.assertFalse(results[0][0])
        self.assertNotIn("secret", results[0][1])

    def test_hub_failure_is_independent(self):
        worker = DockerHubWorker("nginx")
        errors = []
        worker.error.connect(errors.append)
        with patch(
            "app.workers.docker_hub_worker._get_json", side_effect=OSError("offline")
        ):
            worker.run()
        self.assertIn("manual entry still work", errors[0])

    def test_hub_results(self):
        worker = DockerHubWorker("nginx")
        results = []
        worker.result.connect(lambda key, rows: results.append((key, rows)))
        with patch(
            "app.workers.docker_hub_worker._get_json",
            return_value={
                "results": [{"repo_name": "nginx", "is_official": True}],
            },
        ):
            worker.run()
        self.assertEqual(results[0][1][0]["repo_name"], "nginx")


class PageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def test_hub_failure_does_not_disable_creation_or_local_images(self):
        with patch(
            "app.pages.container_create_page.is_container_support_available",
            return_value=True,
        ):
            page = ContainerCreatePage(tasks=TaskGroup())
        page._show_local_images(["nginx:latest"])
        page.image_edit.setText(page.local_list.item(0).text())
        page._hub_request = 1
        page._hub_error(1, "Docker Hub offline")
        self.assertEqual(page.image_edit.text(), "nginx:latest")
        self.assertTrue(page.create_button.isEnabled())
        self.assertEqual(page.local_list.count(), 1)
        page.deleteLater()

    def test_source_switch_keeps_selection_and_manual_entry_available(self):
        with patch(
            "app.pages.container_create_page.is_container_support_available",
            return_value=True,
        ):
            page = ContainerCreatePage(tasks=TaskGroup())
        page._show_local_images(["nginx:latest"])
        page._switch_source("local")
        page.local_list.itemClicked.emit(page.local_list.item(0))
        self.assertEqual(page.image_edit.text(), "nginx:latest")
        page._switch_source("hub")
        page._hub_request = 1
        page._hub_error(1, "Docker Hub offline")
        page._switch_source("manual")
        page.image_edit.setText("redis:latest")
        self.assertEqual(page.image_edit.text(), "redis:latest")
        self.assertIn("redis:latest", page.summary.text())
        self.assertTrue(page.create_button.isEnabled())
        page.deleteLater()

    def test_optional_rows_build_arguments_and_clear_secrets(self):
        with patch(
            "app.pages.container_create_page.is_container_support_available",
            return_value=True,
        ):
            page = ContainerCreatePage(tasks=TaskGroup())
        page._toggle_options()
        self.assertFalse(page.options_panel.isHidden())
        page.port_rows.add_row()
        page.port_rows._rows[0][1].setText("8080")
        page.port_rows._rows[0][2].setText("80")
        page.volume_rows.add_row()
        page.volume_rows._rows[0][1].setText("data")
        page.volume_rows._rows[0][2].setText("/data")
        page.env_rows.add_row()
        page.env_rows._rows[0][1].setText("PASSWORD")
        page.env_rows._rows[0][2].setText("secret")
        self.assertEqual(
            page.env_rows._rows[0][2].echoMode(),
            page.env_rows._rows[0][2].EchoMode.Password,
        )
        page.image_edit.setText("nginx")
        with (
            patch("app.pages.container_create_page.CreateContainerWorker") as worker,
            patch.object(page._tasks, "start"),
        ):
            page.create_container()
            args = worker.call_args.args[0].arguments()
        self.assertIn("8080:80", args)
        self.assertIn("data:/data", args)
        self.assertIn("PASSWORD=secret", args)
        self.assertNotIn("secret", page.summary.text())
        with patch.object(page, "load_local_images"), patch.object(page, "_message"):
            page._created(True, "Created")
        self.assertEqual(page.env_rows.pairs(), [])
        page.deleteLater()


if __name__ == "__main__":
    unittest.main()
