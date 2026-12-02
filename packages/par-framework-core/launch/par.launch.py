# Written by Claude Code
"""
Start the PAR framework: cameras, sensor nodes, the projector app and RViz.

The framework's one entry point. What it starts comes from the par_launch section of the
parameter files; launch arguments override it for one run, an argument left empty keeps the
file's value. Usage:

    ros2 launch par_framework_core par.launch.py profile:=<name>
    ros2 launch par_framework_core par.launch.py camera:=kinect rviz:=true
    ros2 launch par_framework_core par.launch.py profile:=<name> camera:=overhead camera_only:=true

Parameter files. params_file (default: par_setup.yaml) is the base; profile:=<name> adds
config/profiles/<name>.yaml on top of it, holding only what differs for one physical setup. A
profile also has its own calibrations: extrinsics in config/calibration/extrinsics/<name>/,
intrinsics in config/calibration/intrinsics/<name>/; without profile:= the shared folders.

Cameras. par_launch.cameras maps each camera's name to its unit, e.g.
{overhead: 'blackfly:22260470'}, with camera types from the ament index (par_framework_cameras).
Each camera runs in /cameras/<name> (e.g. /cameras/overhead/image_raw) with its mount transform;
the first one is the main camera, whose image RViz shows. camera:= starts one camera instead of
all: a name from par_launch.cameras, or <type>[:<serial>] for a unit the profile does not name.
camera_only:=true starts only the cameras and their mount transforms, e.g. for a preview or a
calibration. An event camera (camera type event) has no camera_info: its events are collected
into image_raw, and the raw events are on /cameras/<name>/events.

Sensor nodes. par_launch.<sensor node> lists the cameras a sensor node runs on, e.g.
fiducials_detector: [overhead]. It runs once per listed camera, in that camera's namespace, so
its outputs belong to the camera (/cameras/overhead/fiducials); the sensor nodes it requires
(required_sensor_nodes) start with it on the same camera. <sensor node>:=false switches it off for
one run, <sensor node>:=true runs it on the only started camera. A detector gets use_compressed
or use_depth when its camera offers image_raw/compressed or depth_registered/image_raw
(DETECTOR_PARAMETER_BY_CAMERA_STREAM). A par_launch key that lists cameras but belongs to no
installed sensor node is logged with the repo to install.

Projection calibration. With ros2-par-framework-calibration installed, one
projection_calibration_server per started camera publishes the camera's stored
projection_corners and projection_mapping (latched, /cameras/<name>/...). Without it the
framework runs in camera pixels.

Projector app. par_launch.projector_app (or projector_app:=) chooses the one app that draws on
the projector: none, or an installed PAR app (ament index par_framework_apps, format in README.md
of par_framework_core). The app gets the projector's display number: projector_display_id:= for
one run; else the display with the projector identity the profile stores (an error when it is not
connected); else par_launch.projector_display_id. It reads the cameras its entry's inputs name,
bound by par_launch.app_inputs, e.g. {demo_app: {camera: overhead}}; an input left unbound reads
the run's only camera.
A run with an app starts only what the app depends on: the cameras its inputs read (for an app
without inputs, the main camera if it requires sensor nodes) and its required sensor nodes on
them. The par_launch.<sensor node> lists are not used then; <sensor node>:=true still adds a node.
camera:=<name> turns this off: that camera starts with its par_launch.<sensor node> lists, plus
what the app requires. start_projector_app:=false starts no app, but every camera, the
par_launch.<sensor node> lists and the sensor nodes the projector app and every app of
par_launch.apps require (the setup wizard's run for tuning sensor nodes).

RViz. rviz:=true (or par_launch.rviz) starts RViz with the main camera's image and one
rviz_bridge per started camera; every camera's frustum, detections and projection calibration
appear in the same displays.

Debugging. debug:=true or false sets the debug parameter (debug windows, previews) of every
sensor node and rviz_bridge started here and of an app started as a node, e.g.
camera:=kinect hand_landmarks:=true gesture_detector:=true debug:=true. An app started through
its own launch file does not get it.
"""

import os
import tempfile

from ament_index_python.packages import get_package_share_directory
from ament_index_python.resources import has_resource
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, GroupAction,
                            IncludeLaunchDescription, LogInfo, OpaqueFunction)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node, SetRemap
from par_framework_core.camera_types import read_camera_entry
from par_framework_core.launch_helpers import (create_camera_actions,
                                               create_camera_choice_launch_argument,
                                               create_profile_launch_argument,
                                               create_projection_calibration_server_node,
                                               create_projector_display_id_launch_argument,
                                               get_cameras_to_start, get_params_file_paths,
                                               get_profile_name, get_projector_display_id)
from par_framework_core.par_apps import (get_app_input_camera_names,
                                         get_par_app_sensor_node_camera_names,
                                         PAR_APP_ENTRY_INPUTS_KEY, PROJECTOR_APP_NONE,
                                         read_offered_par_app_names, read_par_app_entry)
from par_framework_core.par_launch_cameras import (get_camera_namespace, PAR_LAUNCH_CAMERAS_KEY,
                                                   read_profile_cameras)
from par_framework_core.sensor_nodes import (get_sensor_node_name, get_sensor_node_names_by_camera,
                                             get_sensor_node_package_names,
                                             SENSOR_NODE_RESOURCE_TYPE)
from par_framework_core.setup_files import get_installed_par_setup_path, read_launch_section

PACKAGE_NAME = 'par_framework_core'
# The node switches of par_launch, each also a launch argument that overrides it for one run: one
# per installed sensor processing node (get_sensor_node_package_names, from the ament index) and
# these
NON_SENSOR_NODE_LAUNCH_SWITCH_NAMES = ('rviz',)
# Per stream a camera may offer (its entry's streams), the parameter that makes a detector use it,
# and the detectors that have that parameter. A camera passing its own JPEGs through
# (image_raw/compressed) lets the detectors decode them themselves, so its driver only decodes for
# raw subscribers; depth on the colour grid adds the third dimension.
# Simplification: the detectors are listed here; upgrade: each sensor node's entry names the
# streams it can use
DETECTOR_PARAMETER_BY_CAMERA_STREAM = {
    'image_raw/compressed': ('use_compressed',
                             ('object_detector', 'fiducials_detector', 'page_locator')),
    'depth_registered/image_raw': ('use_depth',
                                   ('object_detector', 'fiducials_detector', 'hand_landmarks')),
}
# One RViz configuration for every camera. The camera topics its displays name are remapped onto
# the main camera: (name in the configuration, name relative to the camera's namespace)
RVIZ_CONFIG_FILE_NAME = 'par_framework.rviz'
RVIZ_CAMERA_TOPIC_NAMES = (('/camera/image_raw', 'image_raw'),
                           ('/points2', 'points2'))
# Every camera's rviz_bridge publishes its markers onto the same topics, one RViz display each:
# like an app, RViz shows objects, hands, fiducials and pages whichever camera they came from.
# The marker namespaces carry the camera name. (name relative to the bridge's namespace, name RViz
# reads)
RVIZ_BRIDGE_MARKER_TOPIC_NAMES = (('camera_frustum/markers', '/camera_frustum/markers'),
                                  ('projection_corners/markers', '/projection_corners/markers'),
                                  ('projection_mapping/markers', '/projection_mapping/markers'),
                                  ('objects/markers', '/objects/markers'),
                                  ('hand_landmarks/markers', '/hand_landmarks/markers'),
                                  ('fiducials/markers', '/fiducials/markers'),
                                  ('pages/markers', '/pages/markers'))


def write_rviz_config_copy():
    """Copy the RViz configuration to a temporary file; return its path."""
    rviz_template_path = os.path.join(get_package_share_directory(PACKAGE_NAME), 'config', 'rviz',
                                      RVIZ_CONFIG_FILE_NAME)
    with open(rviz_template_path) as rviz_template_file:
        rviz_config_text = rviz_template_file.read()
    # A copy, so Ctrl+S in RViz cannot overwrite the installed template (with --symlink-install
    # the source file). Simplification: one small file per run is left in the temporary folder.
    # Upgrade: write to a fixed per-user path
    with tempfile.NamedTemporaryFile('w', prefix='par_framework_', suffix='.rviz',
                                     delete=False) as rviz_config_file:
        rviz_config_file.write(rviz_config_text)
        return rviz_config_file.name


def get_projector_app_name(context, launch_section):
    """Return the projector_app launch argument, else par_launch.projector_app (default none)."""
    projector_app_name = LaunchConfiguration('projector_app').perform(context)
    if not projector_app_name:
        projector_app_name = str(launch_section.get('projector_app', PROJECTOR_APP_NONE))
    return projector_app_name


def create_par_app_actions(context, app_package_name, par_app_entry, params_file_paths,
                           projector_display_id, debug_override, app_input_remappings):
    """Start a PAR app from its ament index entry: its executable as a node, or its launch file."""
    if par_app_entry['executable'] is not None:
        app_node_parameters = list(params_file_paths)
        # Convention for apps that draw on the projector: the display is their display_id
        if projector_display_id is not None:
            app_node_parameters.append({'display_id': projector_display_id})
        if debug_override is not None:
            app_node_parameters.append({'debug': debug_override})
        # No name: the node keeps the one it gives itself, which its parameter sections use
        return [Node(package=app_package_name,
                     executable=par_app_entry['executable'],
                     output='screen',
                     emulate_tty=True,
                     parameters=app_node_parameters,
                     remappings=app_input_remappings)]

    launch_file_path = os.path.join(get_package_share_directory(app_package_name), 'launch',
                                    par_app_entry['launch_file'])
    if not os.path.isfile(launch_file_path):
        raise RuntimeError(f'[par.launch]: the PAR app {app_package_name} names the launch file '
                           f'{launch_file_path}, which is not installed: install launch/ in its '
                           f'setup.py data_files (README.md of par_framework_core) and run '
                           f'./scripts/local_build.sh')
    # The arguments every app launch file declares (README.md of par_framework_core)
    app_launch_arguments = {
        'params_file': LaunchConfiguration('params_file').perform(context),
        'profile': get_profile_name(context),
        'display_id': '' if projector_display_id is None else str(projector_display_id),
    }
    # The remappings reach every node the app's launch file starts
    app_input_remap_actions = []
    for app_topic_name, camera_topic_name in app_input_remappings:
        app_input_remap_actions.append(SetRemap(src=app_topic_name, dst=camera_topic_name))
    return [GroupAction([
        *app_input_remap_actions,
        IncludeLaunchDescription(PythonLaunchDescriptionSource(launch_file_path),
                                 launch_arguments=app_launch_arguments.items()),
    ])]


def create_app_input_remappings(app_inputs, camera_name_by_input):
    """
    Return the remappings that point an app's input topics at the cameras bound to its inputs.

    An app with one input reads plain names (pages -> /cameras/overhead/pages); an app with
    several prefixes each with its input (tracking/pages -> /cameras/overhead/pages).
    """
    is_single_input_app = len(app_inputs) == 1
    app_input_remappings = []
    for input_name, topic_names in app_inputs.items():
        camera_namespace = get_camera_namespace(camera_name_by_input[input_name])
        for topic_name in topic_names:
            app_topic_name = f'{input_name}/{topic_name}'
            if is_single_input_app:
                app_topic_name = topic_name
            app_input_remappings.append((app_topic_name, f'{camera_namespace}/{topic_name}'))
    return app_input_remappings


def create_uninstalled_switch_messages(launch_section, launch_switch_names, profile_camera_names):
    """Name every par_launch key that lists cameras but belongs to no installed sensor node."""
    uninstalled_switch_messages = []
    for switch_name, switch_value in launch_section.items():
        if switch_name in launch_switch_names or not isinstance(switch_value, list):
            continue
        # Other par_launch lists (e.g. apps) hold no camera names
        is_list_of_camera_names = bool(switch_value) and all(
            camera_name in profile_camera_names for camera_name in switch_value)
        if not is_list_of_camera_names:
            continue
        uninstalled_switch_messages.append(LogInfo(
            msg=f'[par.launch]: par_launch.{switch_name} lists cameras, but no installed package '
                f'registers {switch_name} as a sensor node (ament index '
                f'{SENSOR_NODE_RESOURCE_TYPE}): add its repo from config/catalog_repos.list to '
                f'config/installed_repos.list and run ./scripts/local_build.sh'))
    return uninstalled_switch_messages


def read_sensor_node_camera_names(launch_section, sensor_node_name, profile_camera_names):
    """Return the cameras par_launch.<sensor node> lists, checked against par_launch.cameras."""
    listed_camera_names = launch_section.get(sensor_node_name, [])
    is_list_of_texts = isinstance(listed_camera_names, list) and all(
        isinstance(camera_name, str) for camera_name in listed_camera_names)
    example_camera_name = 'overhead'
    if profile_camera_names:
        example_camera_name = profile_camera_names[0]
    if not is_list_of_texts:
        raise RuntimeError(f'[par.launch]: par_launch.{sensor_node_name}: '
                           f'{listed_camera_names!r}: list the cameras of par_launch.cameras it '
                           f'runs on, e.g. {sensor_node_name}: [{example_camera_name}], or [] for '
                           f'none')
    unknown_camera_names = []
    for camera_name in listed_camera_names:
        if camera_name not in profile_camera_names:
            unknown_camera_names.append(camera_name)
    if unknown_camera_names:
        raise RuntimeError(f'[par.launch]: par_launch.{sensor_node_name} names '
                           f'{unknown_camera_names}, which par_launch.cameras does not have; '
                           f'known: {profile_camera_names}')
    return listed_camera_names


def get_camera_names_by_sensor_node(context, launch_section, sensor_node_names,
                                    profile_camera_names, started_camera_names,
                                    app_camera_names_by_sensor_node, are_par_launch_lists_read):
    """
    Return, per sensor node, the started cameras it runs on, in the order of the started cameras.

    par_launch.<sensor node> lists them, unless are_par_launch_lists_read is False. The launch
    argument <sensor node>:=false turns every run off for one run, :=true runs the node on the
    only started camera. A sensor node the projector app requires also runs where
    app_camera_names_by_sensor_node says (get_par_app_sensor_node_camera_names).
    """
    camera_names_by_sensor_node = {}
    for sensor_node_name in sensor_node_names:
        argument_value = LaunchConfiguration(sensor_node_name).perform(context)
        if argument_value == '' and not are_par_launch_lists_read:
            listed_camera_names = []
        elif argument_value == '':
            listed_camera_names = read_sensor_node_camera_names(launch_section, sensor_node_name,
                                                                profile_camera_names)
        elif argument_value == 'false':
            listed_camera_names = []
        elif argument_value == 'true':
            if len(started_camera_names) > 1:
                raise RuntimeError(f'[par.launch]: {sensor_node_name}:=true runs the node on the '
                                   f'only camera, but this run starts {started_camera_names}: '
                                   f'list its cameras in par_launch.{sensor_node_name}, or start '
                                   f'one camera with camera:=<name>')
            listed_camera_names = list(started_camera_names)
        else:
            raise RuntimeError(f'[par.launch]: {sensor_node_name}:={argument_value}: use true or '
                               f'false, or leave it out to keep par_launch.{sensor_node_name} '
                               f'from the params_file')
        app_camera_names = app_camera_names_by_sensor_node.get(sensor_node_name, [])
        listed_camera_names = list(listed_camera_names) + app_camera_names
        # Cameras the profile lists but this run does not start (camera:=<name>) are left out
        camera_names = []
        for started_camera_name in started_camera_names:
            if started_camera_name in listed_camera_names:
                camera_names.append(started_camera_name)
        camera_names_by_sensor_node[sensor_node_name] = camera_names
    return camera_names_by_sensor_node


def launch_setup(context):
    """Return the actions the module docstring describes, from par_launch and the arguments."""
    params_file_paths = get_params_file_paths(context)
    launch_section = read_launch_section(params_file_paths)
    cameras_to_start = get_cameras_to_start(context)
    # Simplification: RViz uses the first camera. Upgrade: bind its inputs to cameras as for a
    # PAR app
    main_camera_name = cameras_to_start[0].camera_name
    # read_profile_cameras, not launch_section: the merged section would mix the cameras of
    # several parameter files, while the last file that sets cameras replaces the others. Empty
    # when camera:=<type> runs without a camera list
    profile_camera_names = []
    if PAR_LAUNCH_CAMERAS_KEY in launch_section:
        for profile_camera in read_profile_cameras(params_file_paths):
            profile_camera_names.append(profile_camera.camera_name)
    # Every camera asked for, whatever the projector app needs (e.g. a preview or a calibration)
    if LaunchConfiguration('camera_only').perform(context) == 'true':
        camera_only_actions = []
        for camera_to_start in cameras_to_start:
            camera_only_actions += create_camera_actions(context, camera_to_start)
        return camera_only_actions

    def read_true_false_argument(argument_name):
        """Return True or False from a true/false launch argument, None when it is left empty."""
        argument_value = LaunchConfiguration(argument_name).perform(context)
        if argument_value == '':
            return None
        if argument_value not in ('true', 'false'):
            raise RuntimeError(f'[par.launch]: {argument_name}:={argument_value}: use true or '
                               f'false, or leave it out to keep the value from the params_file')
        return argument_value == 'true'

    sensor_node_names = get_sensor_node_package_names()
    launch_switch_names = tuple(sensor_node_names) + NON_SENSOR_NODE_LAUNCH_SWITCH_NAMES
    # Read before the switches: the framework nodes a PAR app requires are switched on for it
    projector_app_name = get_projector_app_name(context, launch_section)
    # false: everything the apps need runs (their sensor nodes on their cameras), but no app, e.g.
    # to tune those nodes in the setup wizard without an app taking the projector
    is_projector_app_started = (
        LaunchConfiguration('start_projector_app').perform(context) != 'false')
    # Only looked up when an app draws on it, so a run without one works with the projector off
    projector_display_id = None
    if projector_app_name != PROJECTOR_APP_NONE and is_projector_app_started:
        projector_display_id = get_projector_display_id(context, launch_section)
    par_app_entry = None
    required_launch_switch_names = []
    is_par_app = projector_app_name != PROJECTOR_APP_NONE
    if is_par_app:
        par_app_entry = read_par_app_entry(projector_app_name)
        required_launch_switch_names = par_app_entry['required_launch_switches']
        unknown_switch_names = sorted(set(required_launch_switch_names) - set(launch_switch_names))
        if unknown_switch_names:
            raise RuntimeError(f'[par.launch]: the PAR app {projector_app_name} requires unknown '
                               f'launch switches {unknown_switch_names}; known: '
                               f'{list(launch_switch_names)} (a sensor node is known once its '
                               f'package is installed)')

    def is_switch_enabled(switch_name):
        """Return whether a true/false switch (rviz) is on."""
        # Simplification: the app's requirement wins over switch:=false. Upgrade: refuse the
        # combination with a message, if starting an app without its nodes turns out to be useful
        if switch_name in required_launch_switch_names:
            return True
        switch_value = read_true_false_argument(switch_name)
        if switch_value is None:
            return launch_section.get(switch_name, False)
        return switch_value

    # Read before the cameras start: a PAR app's run starts only the cameras the app depends on
    started_camera_names = []
    for camera_to_start in cameras_to_start:
        started_camera_names.append(camera_to_start.camera_name)
    app_input_remappings = []
    app_camera_names_by_sensor_node = {}
    is_app_dependency_run = False
    if is_par_app:
        app_inputs = par_app_entry[PAR_APP_ENTRY_INPUTS_KEY]
        camera_name_by_input = get_app_input_camera_names(
            launch_section, projector_app_name, app_inputs, profile_camera_names,
            started_camera_names)
        app_input_remappings = create_app_input_remappings(app_inputs, camera_name_by_input)
        app_camera_names_by_sensor_node = get_par_app_sensor_node_camera_names(
            par_app_entry, camera_name_by_input, main_camera_name, sensor_node_names)
        # camera:=<name> asks for that camera explicitly, so it starts even when the app does
        # not read it; start_projector_app:=false runs what every offered app needs, below
        is_camera_chosen = context.launch_configurations.get('camera', '') != ''
        is_app_dependency_run = is_projector_app_started and not is_camera_chosen

    launch_actions = []
    if is_app_dependency_run:
        # The cameras the app reads, and those its required sensor nodes run on (the main
        # camera for an app without inputs)
        app_camera_names = list(camera_name_by_input.values())
        for camera_names in app_camera_names_by_sensor_node.values():
            app_camera_names += camera_names
        app_cameras_to_start = []
        for camera_to_start in cameras_to_start:
            if camera_to_start.camera_name in app_camera_names:
                app_cameras_to_start.append(camera_to_start)
        launch_actions.append(LogInfo(msg=f'[par.launch]: projector app {projector_app_name}: '
                                          f'only its cameras and required sensor nodes start, '
                                          f'the par_launch.<sensor node> lists are not used'))
        skipped_camera_names = sorted(set(started_camera_names) - set(app_camera_names))
        if skipped_camera_names:
            launch_actions.append(LogInfo(msg=f'[par.launch]: {projector_app_name} reads none '
                                              f'of the cameras {skipped_camera_names}: they are '
                                              f'not started'))
        cameras_to_start = app_cameras_to_start
        started_camera_names = []
        for camera_to_start in cameras_to_start:
            started_camera_names.append(camera_to_start.camera_name)
        # An app reading no camera keeps the profile's main camera name for RViz's remappings
        if cameras_to_start:
            main_camera_name = cameras_to_start[0].camera_name

    for camera_to_start in cameras_to_start:
        launch_actions += create_camera_actions(context, camera_to_start)
    if len(cameras_to_start) > 1:
        launch_actions.append(LogInfo(msg=f'[par.launch]: the RViz image is the main camera '
                                          f'{main_camera_name} (the first of '
                                          'par_launch.cameras); RViz draws the markers of '
                                          'every camera in the same displays'))

    # Set for every framework node; nodes without a debug parameter ignore it
    debug_override = read_true_false_argument('debug')

    def create_rviz_bridge_node(camera_name):
        """Create rviz_bridge in a camera's namespace, for the outputs of that camera's nodes."""
        node_parameters = list(params_file_paths)
        if debug_override is not None:
            node_parameters.append({'debug': debug_override})
        return Node(
            package='rviz_bridge',
            executable='rviz_bridge',
            name='rviz_bridge_node',
            namespace=get_camera_namespace(camera_name),
            output='screen',
            emulate_tty=True,
            parameters=node_parameters,
            remappings=list(RVIZ_BRIDGE_MARKER_TOPIC_NAMES),
        )

    def create_sensor_node(package_name, camera_name, parameter_overrides):
        """Create a sensor node in its camera's namespace; its sections are /cameras/*/<node>."""
        node_parameters = list(params_file_paths)
        node_parameters.append(parameter_overrides)
        if debug_override is not None:
            node_parameters.append({'debug': debug_override})
        return Node(
            package=package_name,
            executable=package_name,
            name=get_sensor_node_name(package_name),
            namespace=get_camera_namespace(camera_name),
            output='screen',
            emulate_tty=True,
            parameters=node_parameters,
        )

    # Each sensor node runs once per camera it is listed for, in the camera's namespace, where its
    # relative names resolve to that camera's streams and its outputs stay apart from another
    # camera's, e.g. /cameras/overhead/fiducials
    if not is_projector_app_started:
        # A run without the app (the setup wizard's Debug run) starts what every offered app
        # needs, so their sensor nodes can be tuned before one is chosen for the projector
        for offered_app_name in read_offered_par_app_names(launch_section):
            if offered_app_name == projector_app_name:
                continue
            offered_app_entry = read_par_app_entry(offered_app_name)
            offered_camera_name_by_input = get_app_input_camera_names(
                launch_section, offered_app_name, offered_app_entry[PAR_APP_ENTRY_INPUTS_KEY],
                profile_camera_names, started_camera_names)
            offered_camera_names_by_sensor_node = get_par_app_sensor_node_camera_names(
                offered_app_entry, offered_camera_name_by_input, main_camera_name,
                sensor_node_names)
            for sensor_node_name, camera_names in offered_camera_names_by_sensor_node.items():
                merged_camera_names = app_camera_names_by_sensor_node.setdefault(
                    sensor_node_name, [])
                for camera_name in camera_names:
                    if camera_name not in merged_camera_names:
                        merged_camera_names.append(camera_name)
    camera_names_by_sensor_node = get_camera_names_by_sensor_node(
        context, launch_section, sensor_node_names, profile_camera_names, started_camera_names,
        app_camera_names_by_sensor_node, are_par_launch_lists_read=not is_app_dependency_run)
    # A node that reads another one's output (required_sensor_nodes, e.g. page_locator reads
    # fiducials) starts that one along with it, on the same camera
    sensor_node_names_by_camera = get_sensor_node_names_by_camera(camera_names_by_sensor_node,
                                                                  started_camera_names)
    for camera_to_start in cameras_to_start:
        camera_stream_names = read_camera_entry(camera_to_start.camera_type)['streams']
        for sensor_node_name in sensor_node_names_by_camera[camera_to_start.camera_name]:
            sensor_node_overrides = {}
            for stream_name, (parameter_name, detector_names) in (
                    DETECTOR_PARAMETER_BY_CAMERA_STREAM.items()):
                if stream_name in camera_stream_names and sensor_node_name in detector_names:
                    sensor_node_overrides[parameter_name] = True
            launch_actions.append(create_sensor_node(sensor_node_name,
                                                     camera_to_start.camera_name,
                                                     sensor_node_overrides))
    launch_actions += create_uninstalled_switch_messages(launch_section, launch_switch_names,
                                                         profile_camera_names)

    # Publish each camera's stored projection corners and surface-to-projector mapping. Calibration
    # is optional: without ros2-par-framework-calibration the framework runs in camera pixels.
    if has_resource('packages', 'projection_calibration_server'):
        for started_camera in cameras_to_start:
            launch_actions += create_projection_calibration_server_node(
                context, started_camera.camera_name)
    else:
        launch_actions.append(LogInfo(msg='[par.launch]: projection_calibration_server is not '
                                          'installed (ros2-par-framework-calibration): running '
                                          'without a projection calibration'))

    # One app owns the projector: a fullscreen window can only have one on top
    if not is_projector_app_started:
        launch_actions.append(LogInfo(msg=f'[par.launch]: start_projector_app:=false: '
                                          f'{projector_app_name} is not started, only what it '
                                          f'needs'))
    elif is_par_app:
        launch_actions += create_par_app_actions(context, projector_app_name, par_app_entry,
                                                 params_file_paths, projector_display_id,
                                                 debug_override, app_input_remappings)

    if is_switch_enabled('rviz'):
        for camera_to_start in cameras_to_start:
            launch_actions.append(create_rviz_bridge_node(camera_to_start.camera_name))
        rviz_config_path = write_rviz_config_copy()
        rviz_remappings = []
        for configured_topic_name, camera_topic_name in RVIZ_CAMERA_TOPIC_NAMES:
            rviz_remappings.append((configured_topic_name,
                                    f'{get_camera_namespace(main_camera_name)}/{camera_topic_name}'))
        launch_actions.append(Node(
            package='rviz2',
            executable='rviz2',
            # A fixed title: RViz would show the temporary copy's path otherwise
            arguments=['-d', rviz_config_path, '-t', 'PAR Framework - RViz2'],
            remappings=rviz_remappings,
        ))
    return launch_actions


def generate_launch_description():
    default_params_file_path = get_installed_par_setup_path()

    switch_arguments = []
    for sensor_node_name in get_sensor_node_package_names():
        switch_arguments.append(DeclareLaunchArgument(
            sensor_node_name,
            default_value='',
            description=f'false: no {sensor_node_name} in this run; true: run it on the only '
                        f'started camera. Empty runs it on the cameras par_launch.'
                        f'{sensor_node_name} lists in params_file.'))
    for switch in NON_SENSOR_NODE_LAUNCH_SWITCH_NAMES:
        switch_arguments.append(DeclareLaunchArgument(
            switch,
            default_value='',
            description=f'true or false: start {switch} or not. Empty uses '
                        f'par_launch.{switch} from params_file.'))

    return LaunchDescription([
        DeclareLaunchArgument(
            'params_file',
            default_value=default_params_file_path,
            description='Base parameter file with a par_launch section; profile:= adds the '
                        'profile on top of it.'),
        create_profile_launch_argument(),
        create_camera_choice_launch_argument(),
        DeclareLaunchArgument(
            'camera_only',
            default_value='false',
            description='true: start only the cameras and their mount transforms.'),
        *switch_arguments,
        DeclareLaunchArgument(
            'projector_app',
            default_value='',
            description=f'The app on the projector: {PROJECTOR_APP_NONE} or the package of '
                        f'an installed PAR app '
                        f'(ament_index par_framework_apps). Empty uses par_launch.projector_app '
                        f'from params_file.'),
        DeclareLaunchArgument(
            'start_projector_app',
            default_value='true',
            description='false: start no app, but every camera, the par_launch.<sensor node> '
                        'lists and the sensor nodes the projector app and every app of '
                        'par_launch.apps require.'),
        create_projector_display_id_launch_argument(),
        DeclareLaunchArgument(
            'debug',
            default_value='',
            description='true or false: the debug parameter (debug windows and previews, needs '
                        'a display) of every sensor node and rviz_bridge started here and of an '
                        'app started as a node. Empty keeps the values from params_file.'),
        OpaqueFunction(function=launch_setup),
    ])
