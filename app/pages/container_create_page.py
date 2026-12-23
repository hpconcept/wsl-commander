"""Create WSL containers from local, Docker Hub or manually entered images."""

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CheckBox,
    FluentIcon,
    InfoBar,
    InfoBarPosition,
    LineEdit,
    ListWidget,
    PrimaryPushButton,
    PushButton,
    ScrollArea,
    SegmentedWidget,
    SimpleCardWidget,
    StrongBodyLabel,
    SubtitleLabel,
    TitleLabel,
    ToolButton,
)

from app.models.container_create import ContainerCreateSpec
from app.services.tasks import TaskGroup
from app.utils.wslc_locator import is_container_support_available
from app.workers.container_worker import CreateContainerWorker, ListImagesWorker
from app.workers.docker_hub_worker import DockerHubWorker


class OptionRows(QWidget):
    """Repeatable pairs of labelled values, without shell-syntax text boxes."""

    def __init__(self, title, first_hint, second_hint, *, secret=False, parent=None):
        super().__init__(parent)
        self._first_hint = first_hint
        self._second_hint = second_hint
        self._secret = secret
        self._rows = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        heading = QHBoxLayout()
        heading.addWidget(StrongBodyLabel(title))
        heading.addStretch()
        add_button = PushButton(FluentIcon.ADD, "Add")
        add_button.clicked.connect(self.add_row)
        heading.addWidget(add_button)
        layout.addLayout(heading)
        self._items = QVBoxLayout()
        self._items.setSpacing(6)
        layout.addLayout(self._items)

    def add_row(self):
        row = QWidget(self)
        fields = QHBoxLayout(row)
        fields.setContentsMargins(0, 0, 0, 0)
        first = LineEdit()
        first.setPlaceholderText(self._first_hint)
        second = LineEdit()
        second.setPlaceholderText(self._second_hint)
        if self._secret:
            second.setEchoMode(LineEdit.EchoMode.Password)
        remove = ToolButton(FluentIcon.DELETE)
        remove.setToolTip("Remove row")
        remove.clicked.connect(lambda: self.remove_row(row))
        fields.addWidget(first)
        fields.addWidget(second)
        fields.addWidget(remove)
        self._rows.append((row, first, second))
        self._items.addWidget(row)
        first.setFocus()

    def remove_row(self, row):
        self._rows = [entry for entry in self._rows if entry[0] is not row]
        self._items.removeWidget(row)
        row.deleteLater()

    def pairs(self):
        pairs = []
        for _, first, second in self._rows:
            left, right = first.text().strip(), second.text().strip()
            if left or right:
                pairs.append((left, right))
        return pairs

    def clear(self):
        for row, _, _ in list(self._rows):
            self.remove_row(row)


class ContainerCreatePage(ScrollArea):
    container_created = pyqtSignal()

    def __init__(self, parent=None, *, tasks: TaskGroup):
        super().__init__(parent)
        self.setObjectName("ContainerCreatePage")
        self._tasks = tasks
        self._hub_request = 0
        self._loaded_local = False
        self._repository = ""
        self._content = QWidget()
        layout = QVBoxLayout(self._content)
        layout.setContentsMargins(30, 20, 30, 30)
        layout.setSpacing(16)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.setWidget(self._content)
        self.setWidgetResizable(True)

        layout.addWidget(TitleLabel("Create Container"))
        introduction = BodyLabel(
            "Choose an image, then configure and create a WSL container. "
            "Docker Hub browsing is optional."
        )
        introduction.setWordWrap(True)
        layout.addWidget(introduction)

        image_card = SimpleCardWidget()
        image_layout = QVBoxLayout(image_card)
        image_layout.setContentsMargins(20, 16, 20, 16)
        image_layout.setSpacing(12)
        image_layout.addWidget(SubtitleLabel("1  Choose an image"))
        image_layout.addWidget(
            BodyLabel("Pick a source below, or enter an image reference directly.")
        )
        self.source_bar = SegmentedWidget(self)
        self.source_bar.addItem("hub", "Docker Hub", icon=FluentIcon.CLOUD)
        self.source_bar.addItem("local", "Local images", icon=FluentIcon.DOWNLOAD)
        self.source_bar.addItem("manual", "Enter image name", icon=FluentIcon.EDIT)
        self.source_bar.currentItemChanged.connect(self._switch_source)
        image_layout.addWidget(self.source_bar)

        self.hub_panel = QWidget()
        hub_layout = QVBoxLayout(self.hub_panel)
        hub_layout.setContentsMargins(0, 8, 0, 0)
        search_row = QHBoxLayout()
        self.search_edit = LineEdit()
        self.search_edit.setPlaceholderText("Search images, e.g. nginx")
        self.search_edit.returnPressed.connect(self.search_hub)
        search_row.addWidget(self.search_edit)
        self.search_button = PushButton(FluentIcon.SEARCH, "Search")
        self.search_button.clicked.connect(self.search_hub)
        search_row.addWidget(self.search_button)
        hub_layout.addLayout(search_row)
        self.hub_status = CaptionLabel("Search a repository, then choose its tag.")
        self.hub_status.setWordWrap(True)
        hub_layout.addWidget(self.hub_status)
        self.hub_list = ListWidget()
        self.hub_list.setMaximumHeight(170)
        self.hub_list.setVisible(False)
        self.hub_list.itemClicked.connect(self.select_repository)
        hub_layout.addWidget(self.hub_list)
        self.tags_label = CaptionLabel("Choose a tag")
        self.tags_label.hide()
        hub_layout.addWidget(self.tags_label)
        self.tags = ListWidget()
        self.tags.setMaximumHeight(100)
        self.tags.hide()
        self.tags.itemClicked.connect(self.select_tag)
        hub_layout.addWidget(self.tags)
        image_layout.addWidget(self.hub_panel)

        self.local_panel = QWidget()
        local_layout = QVBoxLayout(self.local_panel)
        local_layout.setContentsMargins(0, 8, 0, 0)
        local_layout.addWidget(
            CaptionLabel("Images already downloaded or built in this wslc session")
        )
        self.local_list = ListWidget()
        self.local_list.setMaximumHeight(150)
        self.local_list.itemClicked.connect(
            lambda item: self.image_edit.setText(item.text())
        )
        local_layout.addWidget(self.local_list)
        refresh = PushButton(FluentIcon.SYNC, "Refresh local images")
        refresh.clicked.connect(self.load_local_images)
        local_layout.addWidget(refresh)
        image_layout.addWidget(self.local_panel)

        self.manual_panel = BodyLabel(
            "Enter a public or private image reference below. An image not stored "
            "locally may need internet access to pull."
        )
        self.manual_panel.setWordWrap(True)
        image_layout.addWidget(self.manual_panel)
        image_layout.addWidget(CaptionLabel("Selected image / image reference"))
        self.image_edit = LineEdit()
        self.image_edit.setPlaceholderText(
            "e.g. nginx:latest or registry.example.com/team/app:1.0"
        )
        self.image_edit.textChanged.connect(self._update_summary)
        image_layout.addWidget(self.image_edit)
        layout.addWidget(image_card)
        self.source_bar.setCurrentItem("hub")
        self._switch_source("hub")

        basics = SimpleCardWidget()
        basics_layout = QVBoxLayout(basics)
        basics_layout.setContentsMargins(20, 16, 20, 16)
        basics_layout.setSpacing(10)
        basics_layout.addWidget(SubtitleLabel("2  Configure container"))
        basics_layout.addWidget(CaptionLabel("Container name (optional)"))
        self.name_edit = LineEdit()
        self.name_edit.setPlaceholderText(
            "e.g. web-server — leave blank for an automatic name"
        )
        self.name_edit.textChanged.connect(self._update_summary)
        basics_layout.addWidget(self.name_edit)
        self.start_check = CheckBox("Start immediately after creating")
        self.start_check.setChecked(True)
        self.start_check.toggled.connect(self._update_summary)
        basics_layout.addWidget(self.start_check)
        layout.addWidget(basics)

        optional = SimpleCardWidget()
        optional_layout = QVBoxLayout(optional)
        optional_layout.setContentsMargins(20, 16, 20, 16)
        self.options_toggle = PushButton(FluentIcon.CHEVRON_RIGHT, "Optional settings")
        self.options_toggle.clicked.connect(self._toggle_options)
        optional_layout.addWidget(self.options_toggle)
        self.options_panel = QWidget()
        options_layout = QVBoxLayout(self.options_panel)
        options_layout.setContentsMargins(0, 12, 0, 0)
        options_layout.setSpacing(16)
        self.port_rows = OptionRows(
            "Ports", "Host port (e.g. 8080)", "Container port (e.g. 80 or 53/udp)"
        )
        options_layout.addWidget(self.port_rows)
        self.volume_rows = OptionRows(
            "Volumes", "Source path or volume", "Container path"
        )
        options_layout.addWidget(self.volume_rows)
        self.env_rows = OptionRows("Environment", "Variable name", "Value", secret=True)
        options_layout.addWidget(self.env_rows)
        secret_hint = CaptionLabel(
            "Values are hidden on screen and cleared after successful creation."
        )
        secret_hint.setWordWrap(True)
        options_layout.addWidget(secret_hint)
        self.options_panel.hide()
        optional_layout.addWidget(self.options_panel)
        layout.addWidget(optional)

        action = SimpleCardWidget()
        action_layout = QHBoxLayout(action)
        action_layout.setContentsMargins(20, 16, 20, 16)
        self.summary = BodyLabel("Choose or enter an image to continue.")
        self.summary.setWordWrap(True)
        action_layout.addWidget(self.summary, 1)
        self.create_button = PrimaryPushButton("Create Container")
        self.create_button.clicked.connect(self.create_container)
        action_layout.addWidget(self.create_button)
        layout.addWidget(action)
        self.create_button.setEnabled(is_container_support_available())
        if not is_container_support_available():
            layout.addWidget(CaptionLabel("Requires WSL 2.9.3+ and wslc.exe."))

    def _switch_source(self, source):
        self.hub_panel.setVisible(source == "hub")
        self.local_panel.setVisible(source == "local")
        self.manual_panel.setVisible(source == "manual")

    def _toggle_options(self):
        opened = self.options_panel.isHidden()
        self.options_panel.setVisible(opened)
        self.options_toggle.setIcon(
            FluentIcon.CHEVRON_DOWN_MED if opened else FluentIcon.CHEVRON_RIGHT
        )
        self.options_toggle.setText(
            "Optional settings" if not opened else "Hide optional settings"
        )

    def _update_summary(self, *_):
        image = self.image_edit.text().strip()
        if not image:
            self.summary.setText("Choose or enter an image to continue.")
            return
        name = self.name_edit.text().strip() or "automatic name"
        action = "start" if self.start_check.isChecked() else "create stopped"
        self.summary.setText(f"Image: {image}  •  Name: {name}  •  {action}")

    def showEvent(self, event):
        super().showEvent(event)
        if not self._loaded_local and is_container_support_available():
            self._loaded_local = True
            self.load_local_images()

    def _message(self, text: str, success: bool = False):
        method = InfoBar.success if success else InfoBar.error
        method(
            title="Container creation" if success else "Notice",
            content=text,
            orient=Qt.Orientation.Horizontal,
            isClosable=True,
            position=InfoBarPosition.TOP,
            duration=6500,
            parent=self,
        )

    def load_local_images(self):
        worker = ListImagesWorker(self)
        worker.result.connect(self._show_local_images)
        worker.error.connect(self._message)
        self._tasks.start(worker, "List local images")

    def _show_local_images(self, images):
        self.local_list.clear()
        self.local_list.addItems(images)

    def search_hub(self):
        query = self.search_edit.text().strip()
        if not query:
            self.hub_status.setText("Enter a search term.")
            return
        self._repository = ""
        self.hub_list.clear()
        self.hub_list.hide()
        self.tags.clear()
        self.tags.hide()
        self.tags_label.hide()
        self._start_hub_request(query, tags=False)

    def _start_hub_request(self, query, *, tags):
        self._hub_request += 1
        request_id = self._hub_request
        self.hub_status.setText("Loading Docker Hub…")
        worker = DockerHubWorker(query, tags=tags, parent=self)
        worker.result.connect(
            lambda key, data: self._hub_result(request_id, key, data, tags)
        )
        worker.error.connect(lambda msg: self._hub_error(request_id, msg))
        self._tasks.start(worker, "Browse Docker Hub")

    def _hub_error(self, request_id, message):
        if request_id == self._hub_request:
            self.hub_status.setText(message)

    def _hub_result(self, request_id, key, data, tags):
        if request_id != self._hub_request:
            return
        if tags:
            self.tags.clear()
            self.tags.addItems(data)
            self.tags_label.setVisible(bool(data))
            self.tags.setVisible(bool(data))
            self.hub_status.setText(
                "Select a tag, or enter one manually below."
                if data
                else "No tags found. You can still enter an image reference."
            )
        else:
            self.hub_list.clear()
            for item in data:
                name = item["repo_name"]
                label = f"{name} {'(Official)' if item.get('is_official') else ''} — {item.get('short_description') or ''}"
                self.hub_list.addItem(label)
                self.hub_list.item(self.hub_list.count() - 1).setData(
                    Qt.ItemDataRole.UserRole, name
                )
            self.hub_list.setVisible(bool(data))
            self.hub_status.setText(
                "Select a repository to load tags."
                if data
                else "No results. Local images and manual entry still work."
            )

    def select_repository(self, item):
        self._repository = item.data(Qt.ItemDataRole.UserRole)
        self.image_edit.setText(self._repository)
        self.tags.clear()
        self.tags.hide()
        self.tags_label.hide()
        self._start_hub_request(self._repository, tags=True)

    def select_tag(self, item):
        self.image_edit.setText(f"{self._repository}:{item.text()}")

    def create_container(self):
        spec = ContainerCreateSpec(
            image=self.image_edit.text(),
            name=self.name_edit.text(),
            start=self.start_check.isChecked(),
            ports=[f"{host}:{container}" for host, container in self.port_rows.pairs()],
            volumes=[
                f"{source}:{destination}"
                for source, destination in self.volume_rows.pairs()
            ],
            environment=[f"{key}={value}" for key, value in self.env_rows.pairs()],
        )
        try:
            spec.arguments()
        except ValueError as exc:
            self._message(str(exc))
            return
        self.create_button.setEnabled(False)
        self.create_button.setText("Creating / pulling image…")
        worker = CreateContainerWorker(spec, self)
        worker.done.connect(self._created)
        self._tasks.start(worker, "Create container")

    def _created(self, success, message):
        self.create_button.setEnabled(True)
        self.create_button.setText("Create Container")
        self._message(message, success)
        if success:
            self.env_rows.clear()
            self.load_local_images()
            self.container_created.emit()
