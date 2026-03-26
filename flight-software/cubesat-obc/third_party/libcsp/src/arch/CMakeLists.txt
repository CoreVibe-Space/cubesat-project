# When CMAKE_SYSTEM_NAME is not "Generic" (e.g. Pico SDK sets it to "PICO"),
# libcsp's platform detection sets CSP_POSIX=1 even for cross-compilation
# targets.  Guard the posix subdirectory with NOT CMAKE_CROSSCOMPILING so that
# embedded/FreeRTOS builds correctly fall through to the freertos arch.
if(CSP_POSIX AND NOT CMAKE_CROSSCOMPILING)
  add_subdirectory(posix)
elseif(CSP_FREERTOS)
  add_subdirectory(freertos)
elseif(CSP_ZEPHYR)
  add_subdirectory(zephyr)
endif()
