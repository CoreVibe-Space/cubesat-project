cmake_minimum_required(VERSION 3.20)
project(CSP VERSION 2.2)

# --------------------------------------------------
# Shared libs default (Linux only)
# --------------------------------------------------
if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
  set(DEFAULT_BUILD_SHARED_LIBS ON)
endif()
option(BUILD_SHARED_LIBS "Build using shared libraries" ${DEFAULT_BUILD_SHARED_LIBS})

add_library(csp)
set_target_properties(csp PROPERTIES C_STANDARD 11)
set_target_properties(csp PROPERTIES C_EXTENSIONS ON)

# --------------------------------------------------
# Build type
# --------------------------------------------------
set_property(CACHE CMAKE_BUILD_TYPE PROPERTY STRINGS Debug Release MinSizeRel)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  message(STATUS "No build type selected, default to MinSizeRel")
  set(CMAKE_BUILD_TYPE MinSizeRel CACHE STRING "Build Type" FORCE)
endif()

# --------------------------------------------------
# Options
# --------------------------------------------------
option(CSP_REPRODUCIBLE_BUILDS "" OFF)
option(CSP_HAVE_STDIO "" ON)
option(CSP_ENABLE_CSP_PRINT "" ON)
option(CSP_PRINT_STDIO "" ON)

set(CSP_QFIFO_LEN 15 CACHE STRING "")
set(CSP_PORT_MAX_BIND 16 CACHE STRING "")
set(CSP_CONN_RXQUEUE_LEN 16 CACHE STRING "")
set(CSP_CONN_MAX 8 CACHE STRING "")
set(CSP_BUFFER_SIZE 256 CACHE STRING "")
set(CSP_BUFFER_COUNT 15 CACHE STRING "")
set(CSP_RDP_MAX_WINDOW 5 CACHE STRING "")
set(CSP_RTABLE_SIZE 10 CACHE STRING "")

option(CSP_USE_RDP "" ON)
option(CSP_USE_HMAC "" ON)
option(CSP_USE_PROMISC "" ON)
option(CSP_USE_RTABLE "" OFF)
option(CSP_BUFFER_ZERO_CLEAR "" ON)

option(CSP_ENABLE_PYTHON3_BINDINGS "" OFF)
option(CSP_BUILD_SAMPLES "" OFF)

option(CSP_FIXUP_V1_ZMQ_LITTLE_ENDIAN "" ON)
option(CSP_ENABLE_KISS_CRC "" ON)

# --------------------------------------------------
# PLATFORM DETECTION (FIXED)
# --------------------------------------------------

# POSIX = Linux + macOS + BSD; exclude cross-compilation targets (e.g. Pico SDK
# sets CMAKE_SYSTEM_NAME to "PICO" rather than CMake's "Generic" convention,
# so the STREQUAL "Generic" guard alone is insufficient).
if(UNIX AND NOT CMAKE_SYSTEM_NAME STREQUAL "Generic" AND NOT CMAKE_CROSSCOMPILING)
  set(CSP_POSIX 1)
endif()

# Platform specialization
if(CMAKE_SYSTEM_NAME STREQUAL "Linux")
  set(CSP_PLATFORM_LINUX 1)
elseif(CMAKE_SYSTEM_NAME STREQUAL "Darwin")
  set(CSP_PLATFORM_MACOS 1)
elseif(CMAKE_SYSTEM_NAME STREQUAL "CYGWIN")
  set(CSP_PLATFORM_CYGWIN 1)
endif()

# Embedded targets

# Embedded targets
if(CMAKE_SYSTEM_NAME STREQUAL "Generic" OR CMAKE_SYSTEM_NAME STREQUAL "PICO")
  string(TOLOWER "${CSP_SYSTEM_NAME}" csp_system_name)
  if(csp_system_name STREQUAL "freertos" OR CMAKE_SYSTEM_NAME STREQUAL "PICO")
    set(CSP_FREERTOS 1)
    set(CSP_POSIX 0)
    target_compile_definitions(csp PRIVATE CSP_FREERTOS=1 CSP_POSIX=0)
  elseif(csp_system_name STREQUAL "zephyr")
    set(CSP_ZEPHYR 1)
  else()
    message(FATAL_ERROR "Unsupported system ${CSP_SYSTEM_NAME}")
  endif()
endif()

# --------------------------------------------------
# Linux-only packages
# --------------------------------------------------
if(CSP_PLATFORM_LINUX)

  include(CheckIncludeFiles)
  check_include_files(sys/socket.h HAVE_SYS_SOCKET_H)
  check_include_files(arpa/inet.h HAVE_ARPA_INET_H)

  find_package(Threads REQUIRED)
  find_package(PkgConfig)

  if(PKG_CONFIG_FOUND)

    pkg_search_module(LIBYAML yaml-0.1)
    if(LIBYAML_FOUND)
      set(CSP_HAVE_LIBYAML 1)
    endif()

    pkg_search_module(LIBZMQ libzmq)
    if(LIBZMQ_FOUND)
      set(CSP_HAVE_LIBZMQ 1)
    endif()

    pkg_search_module(LIBSOCKETCAN libsocketcan)
    if(LIBSOCKETCAN_FOUND)
      set(CSP_HAVE_LIBSOCKETCAN 1)
    endif()

    pkg_search_module(CHECK check)
    if(CHECK_FOUND)
      set(CSP_HAVE_CHECK 1)
    endif()
  endif()
endif()

# --------------------------------------------------
# Includes
# --------------------------------------------------
file(REAL_PATH include csp_inc)
file(REAL_PATH src csp_inc_src)

list(APPEND csp_inc ${CMAKE_CURRENT_BINARY_DIR}/include)

target_include_directories(csp
  PUBLIC ${csp_inc}
  PRIVATE ${csp_inc_src}
)

# --------------------------------------------------
# Common warnings
# --------------------------------------------------
add_library(csp_common INTERFACE)

if(CSP_POSIX)
  target_compile_options(csp_common INTERFACE
    -Wall
    -Wcast-align
    -Wextra
    -Wmissing-prototypes
    -Wpedantic
    -Wpointer-arith
    -Wshadow
    -Wwrite-strings
    $<$<C_COMPILER_ID:Clang>:-Wno-gnu-zero-variadic-macro-arguments>)
endif()

target_link_libraries(csp PRIVATE csp_common)

# --------------------------------------------------
# Sources
# --------------------------------------------------
add_subdirectory(src)
add_subdirectory(unittests)

if(NOT CMAKE_SYSTEM_NAME STREQUAL "CYGWIN")
  add_subdirectory(examples)
  add_subdirectory(samples)
endif()

# --------------------------------------------------
# Python bindings
# --------------------------------------------------
if(CSP_ENABLE_PYTHON3_BINDINGS)
  find_package(Python3 COMPONENTS Development.Module)
  if(Python3_Development.Module_FOUND)
    Python3_add_library(libcsp_py3 MODULE WITH_SOABI src/bindings/python/pycsp.c)
    target_include_directories(libcsp_py3 PUBLIC ${csp_inc})
    target_link_libraries(libcsp_py3 PUBLIC csp)
  else()
    message(FATAL_ERROR "Python dev module not found")
  endif()
endif()

# --------------------------------------------------
# Autoconfig
# --------------------------------------------------
configure_file(csp_autoconfig.h.in include/csp/autoconfig.h)

# --------------------------------------------------
# Install
# --------------------------------------------------
if(NOT CSP_ZEPHYR)
  install(TARGETS csp LIBRARY COMPONENT runtime)
  install(DIRECTORY
    ${CMAKE_CURRENT_BINARY_DIR}/include/
    ${CMAKE_CURRENT_SOURCE_DIR}/include/
    TYPE INCLUDE
    FILES_MATCHING PATTERN "*.h*")
endif()