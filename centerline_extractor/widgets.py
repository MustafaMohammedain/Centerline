"""Link the generalization switch to its advanced controls in the Processing dialog."""
from processing.gui.wrappers import DIALOG_STANDARD, dialogTypes
from qgis.gui import QgsAbstractProcessingParameterWidgetWrapper, QgsGui
from qgis.PyQt.QtWidgets import QCheckBox

from .algorithm import CLEANUP_DEFAULTS


class GeneralizeWidget(QgsAbstractProcessingParameterWidgetWrapper):
    def __new__(cls, parameter, dialog, row=0, col=0):
        # Batch and model dialogs provide their own value and expression editors.
        kind = dialogTypes.get(type(dialog).__name__, DIALOG_STANDARD)
        if kind != DIALOG_STANDARD:
            return QgsGui.processingGuiRegistry().createParameterWidgetWrapper(parameter, kind)
        return super().__new__(cls)

    def __init__(self, parameter, dialog, row=0, col=0):
        super().__init__(parameter, DIALOG_STANDARD)

    def createLabel(self):
        return None

    def createWidget(self):
        definition = self.parameterDefinition()
        self.checkbox = QCheckBox(definition.description())
        self.checkbox.setToolTip(definition.toolTip())
        self.checkbox.toggled.connect(self.notify_change)
        return self.checkbox

    def notify_change(self):
        self.widgetValueHasChanged.emit(self)

    def setWidgetValue(self, value, context):
        self.checkbox.setChecked(str(value).lower() in ("true", "1"))

    def widgetValue(self):
        return self.checkbox.isChecked()

    def postInitialize(self, wrappers):
        for wrapper in wrappers:
            key = wrapper.parameterDefinition().name()
            if key != "CORNER_STYLE" and key not in CLEANUP_DEFAULTS:
                continue
            for control in (wrapper.wrappedWidget(), wrapper.wrappedLabel()):
                if control is not None:
                    control.setEnabled(self.checkbox.isChecked())
                    self.checkbox.toggled.connect(control.setEnabled)
