import QtQuick 2.6
import Sailfish.Silica 1.0

CoverBackground {
    id: coverRoot

    property var appWindowRef

    CoverActionList {
        enabled: !!appWindowRef
        CoverAction {
            iconSource: "image://theme/icon-cover-refresh"
            onTriggered: appWindowRef.refreshRequested()
        }
    }

    readonly property int onCount: appWindowRef ? appWindowRef.coverOnCount : 0
    readonly property int offCount: appWindowRef ? appWindowRef.coverOffCount : 0
    readonly property int unavailableCount: appWindowRef ? appWindowRef.coverUnavailableCount : 0
    readonly property int totalCount: appWindowRef ? appWindowRef.coverPlugCount : 0

    Column {
        anchors {
            fill: parent
            topMargin: Theme.paddingMedium
            leftMargin: Theme.paddingMedium
            rightMargin: Theme.paddingMedium
            bottomMargin: Theme.paddingLarge
        }
        spacing: Theme.paddingSmall

        Label {
            width: parent.width
            text: "Felis Plug"
            truncationMode: TruncationMode.Fade
            horizontalAlignment: Text.AlignHCenter
            color: Theme.highlightColor
            font.pixelSize: Theme.fontSizeLarge
        }

        Label {
            width: parent.width
            text: qsTr("EZVIZ smart plugs")
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Theme.fontSizeTiny
            horizontalAlignment: Text.AlignHCenter
            color: Theme.secondaryColor
            font.pixelSize: Theme.fontSizeSmall
        }

        Row {
            width: parent.width
            spacing: Theme.paddingLarge

            Item {
                width: (parent.width - parent.spacing) / 2
                height: onColumn.height + Theme.paddingLarge

                Rectangle {
                    anchors.fill: parent
                    radius: Theme.paddingMedium
                    color: "#18263a"
                    opacity: 0.95
                }

                Column {
                    id: onColumn
                    width: parent.width
                    anchors.centerIn: parent
                    spacing: Theme.paddingSmall

                    Label {
                        width: parent.width
                        text: qsTr("On")
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: Theme.fontSizeTiny
                        horizontalAlignment: Text.AlignHCenter
                        color: Theme.primaryColor
                        font.pixelSize: Theme.fontSizeSmall
                    }

                    Label {
                        width: parent.width
                        text: onCount
                        horizontalAlignment: Text.AlignHCenter
                        color: "#38d67a"
                        font.pixelSize: Theme.fontSizeHuge
                    }
                }
            }

            Item {
                width: (parent.width - parent.spacing) / 2
                height: offColumn.height + Theme.paddingLarge

                Rectangle {
                    anchors.fill: parent
                    radius: Theme.paddingMedium
                    color: "#18263a"
                    opacity: 0.95
                }

                Column {
                    id: offColumn
                    width: parent.width
                    anchors.centerIn: parent
                    spacing: Theme.paddingSmall

                    Label {
                        width: parent.width
                        text: qsTr("Off")
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: Theme.fontSizeTiny
                        horizontalAlignment: Text.AlignHCenter
                        color: Theme.primaryColor
                        font.pixelSize: Theme.fontSizeSmall
                    }

                    Label {
                        width: parent.width
                        text: offCount
                        horizontalAlignment: Text.AlignHCenter
                        color: Theme.secondaryHighlightColor
                        font.pixelSize: Theme.fontSizeHuge
                    }
                }
            }
        }

        Label {
            width: parent.width
            text: qsTr("Unavailable: %1").arg(unavailableCount)
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Theme.fontSizeTiny
            horizontalAlignment: Text.AlignHCenter
            color: unavailableCount > 0 ? Theme.highlightColor : Theme.secondaryColor
            font.pixelSize: Theme.fontSizeSmall
        }

        Label {
            width: parent.width
            text: qsTr("Total plugs: %1").arg(totalCount)
            fontSizeMode: Text.HorizontalFit
            minimumPixelSize: Theme.fontSizeTiny
            horizontalAlignment: Text.AlignHCenter
            color: Theme.secondaryColor
            font.pixelSize: Theme.fontSizeSmall
        }
    }
}
