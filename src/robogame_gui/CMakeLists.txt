cmake_minimum_required(VERSION 3.16)
project(robogame_gui)

# moc the .hh header too.
cmake_policy(SET CMP0100 NEW)

find_package(ament_cmake REQUIRED)
find_package(gz_gui_vendor REQUIRED)
find_package(gz_msgs_vendor REQUIRED)
find_package(gz_plugin_vendor REQUIRED)
find_package(gz_transport_vendor REQUIRED)

# Gazebo Jetty (ROS Lyrical, Ubuntu 26.04) names its libraries without a
# version and uses Qt 6. Gazebo Harmonic (ROS Jazzy, Ubuntu 24.04) puts a
# version on each name and uses Qt 5.
find_package(gz-gui8 QUIET)
if(NOT gz-gui8_FOUND)
  find_package(gz-gui REQUIRED)
  set(GUI_LIBS gz-gui::gz-gui gz-msgs::gz-msgs gz-plugin::register
      gz-transport::gz-transport)
  find_package(gz-msgs REQUIRED)
  find_package(gz-plugin REQUIRED COMPONENTS register)
  find_package(gz-transport REQUIRED)
  find_package(Qt6 REQUIRED COMPONENTS Core Quick Qml)
  set(QT_LIBS Qt6::Core Qt6::Quick Qt6::Qml)
else()
  find_package(gz-msgs10 REQUIRED)
  find_package(gz-plugin2 REQUIRED COMPONENTS register)
  find_package(gz-transport13 REQUIRED)
  find_package(Qt5 REQUIRED COMPONENTS Core Quick Qml)
  set(GUI_LIBS gz-gui8::gz-gui8 gz-msgs10::gz-msgs10 gz-plugin2::register
      gz-transport13::gz-transport13)
  set(QT_LIBS Qt5::Core Qt5::Quick Qt5::Qml)
endif()

set(CMAKE_AUTOMOC ON)
set(CMAKE_AUTORCC ON)
set(CMAKE_CXX_STANDARD 17)

# gz-gui finds a plugin by its library name, libRobogameView.so, and its
# QML at :/RobogameView/RobogameView.qml.
add_library(RobogameView SHARED
  src/RobogameView.cc
  src/RobogameView.hh
  src/RobogameView.qrc
)
target_link_libraries(RobogameView ${GUI_LIBS} ${QT_LIBS})

# sim.launch.py adds this to GZ_GUI_PLUGIN_PATH.
install(TARGETS RobogameView LIBRARY DESTINATION lib/${PROJECT_NAME})

ament_package()
