import QtQuick 2.6
import Sailfish.Silica 1.0

Page {
    allowedOrientations: Orientation.All

    SilicaFlickable {
        anchors.fill: parent
        contentHeight: aboutColumn.height + Theme.paddingLarge

        VerticalScrollDecorator {}

        Column {
            id: aboutColumn
            width: parent.width
            spacing: Theme.paddingMedium

            PageHeader { title: qsTr("About") }

            Image {
                anchors.horizontalCenter: parent.horizontalCenter
                width: Math.min(parent.width - 2 * Theme.horizontalPageMargin, Theme.itemSizeHuge * 1.4)
                height: width
                source: "../harbour-felisplug.png"
                fillMode: Image.PreserveAspectFit
                smooth: true
            }

            SectionHeader { text: qsTr("Felis Plug for EZVIZ") }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                text: qsTr("Version %1").arg(Qt.application.version || "—")
                font.pixelSize: Theme.fontSizeSmall
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                text: qsTr("Unofficial Sailfish OS client for controlling EZVIZ smart plugs through the EZVIZ consumer cloud.")
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeSmall
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                text: qsTr("Created by Michal with the assistance of Klára (AI).")
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeSmall
            }

            Button {
                anchors.horizontalCenter: parent.horizontalCenter
                text: qsTr("Source code on GitHub")
                onClicked: Qt.openUrlExternally("https://github.com/MiPal666/FelisPlug")
            }

            Button {
                anchors.horizontalCenter: parent.horizontalCenter
                text: qsTr("More Felis applications")
                onClicked: Qt.openUrlExternally("https://apps.feliscatus.cz")
            }

            SectionHeader { text: qsTr("Privacy and disclaimer") }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                text: qsTr("This application is not affiliated with, endorsed by, or sponsored by EZVIZ or Hikvision.")
                wrapMode: Text.Wrap
                color: Theme.secondaryColor
                font.pixelSize: Theme.fontSizeSmall
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                text: qsTr("Your EZVIZ password is never stored. Session tokens and account information are stored locally for subsequent launches.")
                wrapMode: Text.Wrap
                color: Theme.secondaryColor
                font.pixelSize: Theme.fontSizeSmall
            }

            SectionHeader { text: qsTr("License") }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                text: qsTr("This app is free software under the GNU General Public License, version 3 or any later version (GPL-3.0-or-later). It is provided without warranty. Parts of the EZVIZ backend are based on pyEzvizApi, licensed under Apache 2.0.")
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeSmall
            }

            Button {
                anchors.horizontalCenter: parent.horizontalCenter
                text: qsTr("GNU GPL v3")
                onClicked: Qt.openUrlExternally("https://www.gnu.org/licenses/gpl-3.0.html")
            }
        }
    }
}
