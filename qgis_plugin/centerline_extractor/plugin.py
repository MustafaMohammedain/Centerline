from qgis.core import QgsApplication, QgsProcessingProvider

from .algorithm import ExtractCenterlines, centerline_icon


class CenterlineProvider(QgsProcessingProvider):
    def id(self):
        return "centerline_extractor"

    def name(self):
        return "Centerline"

    def icon(self):
        return centerline_icon()

    def loadAlgorithms(self):
        self.addAlgorithm(ExtractCenterlines())


class CenterlinePlugin:
    def __init__(self):
        self.provider = None

    def initGui(self):
        self.provider = CenterlineProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)

    def unload(self):
        if self.provider is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider = None
