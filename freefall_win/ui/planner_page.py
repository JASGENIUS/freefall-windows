"""One page of the settings window: a planner, its key and its model."""

from __future__ import annotations

import html
import logging
import threading

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QBrush, QFont, QPalette
from PySide6.QtWidgets import (
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import api_keys, api_providers, model_lists, settings
from ..api_providers import API_PROVIDERS
from ..model_lists import ListProblem, Model
from . import theme

log = logging.getLogger("freefall_win")

ABOUT_PLANS = {
    settings.PLANNER_CLAUDE: "Uses the Claude plan you are signed in to with Claude Code. It needs no API key.",
    settings.PLANNER_CODEX: "Uses the ChatGPT plan you are signed in to with the Codex CLI. It needs no API key. "
    "Codex picks the model, or takes the one in its own settings.",
}
CLAUDE_MODELS = tuple(Model(name, f"Claude {name.title()}") for name in ("sonnet", "opus", "haiku", "fable"))
SUGGESTED = "Suggested"
ROW_HEIGHT = 30
PAGE_TITLE = 28  # pixels
TITLE_WIDTH = 270  # the rest of a row is for the name the service uses
NAME = Qt.ItemDataRole.UserRole


def soft(text: str = "") -> QLabel:
    """A line of explanation."""
    label = QLabel(text)
    label.setWordWrap(True)
    label.setForegroundRole(QPalette.ColorRole.PlaceholderText)
    return label


def heading(text: str = "", pixels: float = 16) -> QLabel:
    label = QLabel(text)
    label.setFont(theme.title_font(pixels))
    return label


class PlannerPage(QWidget):
    chosen = Signal(str, str)  # (planner, model). The model is empty where there is none to pick
    key_requested = Signal(str)
    key_removed = Signal(str)
    _listed = Signal(str, int, object)  # (service, which question, the models or what went wrong) from a thread

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("page")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.planner = settings.PLANNER_CLAUDE
        self._current = settings.Settings()
        self._lists: dict[str, tuple[Model, ...]] = {}  # what the services said since Freefall was started
        self._problems: dict[str, str] = {}
        self._asked = 0  # a new key makes the answer to an older question worthless
        self._waiting = ""

        self.title = heading(pixels=PAGE_TITLE)
        self.about = soft()
        self.key_title = heading("API key")
        self.key_row = self._build_key_row()
        self.model_title = heading("Model")
        self.search = self._build_search()
        self.models = self._build_models()
        self.note = soft()
        self.use_button = QPushButton()
        self.use_button.setObjectName("primary")
        self.use_button.clicked.connect(self._use)
        self._lay_out()
        self._listed.connect(self._on_listed)

    def _build_key_row(self) -> QWidget:
        self.key_state = QLabel()
        self.key_button = QPushButton()
        self.key_button.clicked.connect(lambda: self.key_requested.emit(self.planner))
        self.remove_button = QPushButton("Remove")
        self.remove_button.clicked.connect(lambda: self.key_removed.emit(self.planner))
        self.key_link = QLabel()
        self.key_link.setOpenExternalLinks(True)
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        for part in (self.key_state, self.key_button, self.remove_button):
            row.addWidget(part)
        row.addStretch(1)
        row.addWidget(self.key_link)
        return widget

    def _build_search(self) -> QLineEdit:
        search = QLineEdit()
        search.setClearButtonEnabled(True)
        search.setPlaceholderText("Search, or type a model's name")
        search.setMaxLength(api_providers.MAX_MODEL_CHARS)
        search.textChanged.connect(self._fill)
        search.returnPressed.connect(lambda: self._use() if search.text().strip() else None)
        return search

    def _build_models(self) -> QTreeWidget:
        models = QTreeWidget()
        models.setAccessibleName("Models")
        models.setColumnCount(2)
        models.setHeaderHidden(True)
        models.setRootIsDecorated(False)
        models.setIndentation(0)
        models.setUniformRowHeights(True)
        models.header().setStretchLastSection(True)
        models.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        models.header().resizeSection(0, TITLE_WIDTH)
        models.currentItemChanged.connect(lambda *_: self._show_button())
        models.itemActivated.connect(lambda *_: self._use())
        return models

    def _lay_out(self) -> None:
        footer = QHBoxLayout()
        footer.addWidget(self.note, 1)
        footer.addWidget(self.use_button, 0, Qt.AlignmentFlag.AlignBottom)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 22, 32, 22)
        layout.setSpacing(8)
        layout.addWidget(self.title)
        layout.addWidget(self.about)
        layout.addSpacing(8)
        layout.addWidget(self.key_title)
        layout.addWidget(self.key_row)
        layout.addSpacing(8)
        layout.addWidget(self.model_title)
        layout.addWidget(self.search)
        layout.addWidget(self.models, 1)
        layout.addStretch(0)
        layout.addLayout(footer)

    # ------------------------------------------------------------- what is shown
    def show_planner(self, planner: str, current: settings.Settings) -> None:
        """This planner's page. The list of a service is asked for when there is a key for it."""
        if planner != self.planner:
            self.models.clear()  # what was picked there means nothing here
            self.search.clear()
        self.planner, self._current = planner, current
        self.title.setText(settings.PLANNER_NAMES[planner])
        provider = API_PROVIDERS.get(planner)
        self.about.setText(provider.terms if provider else ABOUT_PLANS[planner])
        for part in (self.key_title, self.key_row):
            part.setVisible(provider is not None)
        for part in (self.model_title, self.search, self.models):
            part.setVisible(planner != settings.PLANNER_CODEX)
        if provider is not None:
            self._show_key(provider)
            if self._may_ask and planner not in self._lists and self._waiting != planner:
                self._ask(planner)
        self._fill()

    def key_changed(self, service: str) -> None:
        """Another key may see other models."""
        self._lists.pop(service, None)
        self._problems.pop(service, None)
        self._asked += 1
        self._waiting = ""

    def _show_key(self, provider: api_providers.ApiProvider) -> None:
        source = api_keys.source(provider.name)
        self.key_state.setText(
            {
                api_keys.SAVED: "Saved in Windows Credential Manager on this PC",
                api_keys.FROM_WINDOWS: f"From the Windows variable {provider.key_env}",
            }.get(source, "No key yet")
        )
        self.key_button.setText(
            {api_keys.SAVED: "Change...", api_keys.FROM_WINDOWS: "Use another..."}.get(source, "Add key...")
        )
        self.remove_button.setVisible(source == api_keys.SAVED)
        self.key_link.setText(f'<a href="{html.escape(provider.key_page)}">Get a key</a>')

    @property
    def _has_key(self) -> bool:
        return self.planner in settings.PLANS or bool(api_keys.source(self.planner))

    @property
    def _may_ask(self) -> bool:
        """Whether to ask for the list. A key the user did not give to Freefall, but keeps in a Windows variable, is
        only used once they plan with that service. Looking at its page is not enough."""
        source = api_keys.source(self.planner)
        given = source == api_keys.SAVED or self._current.planner == self.planner
        return bool(source) and (given or not model_lists.sends_key(self.planner))

    @property
    def _model_in_use(self) -> str:
        """The model this planner has now, or would start with."""
        if self.planner in API_PROVIDERS:
            return self._current.api_model(self.planner)
        return self._current.claude_model if self.planner == settings.PLANNER_CLAUDE else ""

    # ------------------------------------------------------------- the list
    def _ask(self, service: str) -> None:
        self._asked += 1
        self._waiting, question = service, self._asked

        def work() -> None:
            try:
                answer: object = model_lists.fetch(service)
            except ListProblem as exc:
                answer = str(exc)
            except Exception as exc:  # noqa: BLE001 - whatever it is, the page must not say "Asking" for ever
                log.error("the models of %s could not be read: %s", service, type(exc).__name__)
                answer = f"Something went wrong while asking {API_PROVIDERS[service].title} for its models."
            self._listed.emit(service, question, answer)

        threading.Thread(target=work, name="freefall-models", daemon=True).start()

    def _on_listed(self, service: str, question: int, answer: object) -> None:
        if question != self._asked:
            return
        self._waiting = ""
        if isinstance(answer, str):
            self._problems[service] = answer
        else:
            self._lists[service] = answer
            self._problems.pop(service, None)
        if service == self.planner:
            self._fill()

    def _groups(self) -> list[tuple[str, tuple[Model, ...]]]:
        if self.planner == settings.PLANNER_CLAUDE:
            groups = [("", CLAUDE_MODELS)]
        elif self.planner in API_PROVIDERS:
            listed = self._lists.get(self.planner, ())
            picks = model_lists.picks(self.planner, listed)
            suggested = {model.name for model in picks}
            rest = tuple(model for model in listed if model.name not in suggested)
            groups = [(SUGGESTED, picks), (f"More from {API_PROVIDERS[self.planner].title}", rest)]
        else:
            return []
        known = {model.name for _title, models in groups for model in models}
        picked = self._current.planner == self.planner or self.planner in self._current.api_models
        if picked and self._model_in_use not in known:  # typed by hand once, or not for this key
            groups.insert(0, ("", (Model(self._model_in_use, self._model_in_use),)))
        return groups

    def _fill(self) -> None:
        """The models that match the search, with the one that was selected, or the one in use, selected."""
        selected = self.selected or self._model_in_use
        wanted = self.search.text().strip()
        words = wanted.lower().split()
        self.models.blockSignals(True)
        self.models.clear()
        names = []
        for title, models in self._groups():
            found = [m for m in models if all(word in f"{m.title} {m.name}".lower() for word in words)]
            if found and title:
                self._add_title(title)
            for model in found:
                names.append(model.name)
                self._add(model.title, model.name)
        if wanted in names:
            selected = wanted
        elif wanted and self._takes(wanted):
            self._add(f'Use "{wanted}"', wanted)
            names.append(wanted)
        if selected not in names and names:
            selected = self._model_in_use if self._model_in_use in names else names[0]
        self._select(selected)
        self.models.blockSignals(False)
        self._show_note()
        self._show_button()

    def _is_listed(self, name: str) -> bool:
        return any(model.name == name for model in self._lists.get(self.planner, ()))

    def _takes(self, name: str) -> bool:
        if self.planner == settings.PLANNER_CLAUDE:
            return settings.is_model_name(name) and not api_providers.looks_like_key(name)
        return api_providers.is_model_name(name)

    def _add_title(self, text: str) -> None:
        item = QTreeWidgetItem([text, ""])
        item.setFlags(Qt.ItemFlag.NoItemFlags)  # not a model: it cannot be picked
        item.setFont(0, theme.text_font(12, QFont.Weight.DemiBold))
        item.setSizeHint(0, QSize(0, ROW_HEIGHT))
        self.models.addTopLevelItem(item)
        item.setFirstColumnSpanned(True)

    def _add(self, title: str, name: str) -> None:
        item = QTreeWidgetItem([title, "" if name in title else name])
        item.setData(0, NAME, name)
        item.setSizeHint(0, QSize(0, ROW_HEIGHT))
        item.setToolTip(0, f"<qt>{html.escape(title)}<br>{html.escape(name)}</qt>")  # Qt would read tags in it
        item.setForeground(1, QBrush(self.palette().placeholderText()))
        if name == self._model_in_use and self._current.planner == self.planner:
            font = item.font(0)
            font.setBold(True)  # like the planner in use, in the list on the left
            item.setFont(0, font)
        self.models.addTopLevelItem(item)

    def _select(self, name: str) -> None:
        for index in range(self.models.topLevelItemCount()):
            item = self.models.topLevelItem(index)
            if item.data(0, NAME) == name:
                self.models.setCurrentItem(item)
                return

    @property
    def selected(self) -> str:
        """The model that is picked in the list. Empty when there is none."""
        item = self.models.currentItem()
        return (item.data(0, NAME) or "") if item is not None else ""

    def _show_note(self) -> None:
        provider = API_PROVIDERS.get(self.planner)
        if api_providers.looks_like_key(self.search.text().strip()):
            self.note.setText("That looks like an API key. Keys go under API key, on the page of their service.")
            return
        if provider is None:
            self.note.setText("")
            return
        listed = self._lists.get(self.planner, ())
        if self._waiting == self.planner:
            text = f"Asking {provider.title} for its models ..."
        elif self.planner in self._problems:
            text = self._problems[self.planner]
        elif not self._has_key:
            text = f"Add a key to use {provider.title} and to see every model it has."
        elif not self._may_ask:
            text = f"Plan with {provider.title} to see every model it has."
        elif listed and self._current.planner == self.planner and not self._is_listed(self._model_in_use):
            text = f"{provider.title} doesn't list {self._model_in_use} for this key. If it fails, pick another one."
        elif any(model.sees is None for model in listed):
            text = f"{provider.title} doesn't say which models can see pictures. Freefall needs one that can."
        else:
            text = "Only models that can see your screen are listed." if listed else ""
        self.note.setText(text)

    # ------------------------------------------------------------- using it
    def _show_button(self) -> None:
        in_use = self._current.planner == self.planner
        same = self.planner == settings.PLANNER_CODEX or self.selected == self._model_in_use
        if in_use:
            self.use_button.setText("In use" if same else "Use this model")
        else:
            self.use_button.setText(f"Plan with {settings.PLANNER_NAMES[self.planner]}")
        picked = self.planner == settings.PLANNER_CODEX or bool(self.selected)
        self.use_button.setEnabled(self._has_key and picked and not (in_use and same))

    def _use(self) -> None:
        if self.use_button.isEnabled():
            self.chosen.emit(self.planner, self.selected)
