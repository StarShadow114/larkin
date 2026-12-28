cmake_minimum_required(VERSION 3.16)
project(larkin_cpp LANGUAGES CXX)

# 0.3.1-Snapshot1-Phase8 — the C++ line of the Larkin compiler.
# Restricted C++ subset: no RTTI, no exceptions, no third-party libraries.
# The Python 0.2.5 toolchain in ../larkin/ is the golden oracle.

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()

add_compile_options(-fno-rtti -fno-exceptions -Wall -Wextra -Wno-unused-parameter)
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  add_compile_options(-Wno-unused-but-set-variable)
endif()

set(LARKIN_CPP_VERSION "0.3.1-Snapshot1-Phase8")

add_library(larkin_core STATIC
  src/core.cpp
  src/lexer.cpp
  src/macros.cpp
  src/imports.cpp
  src/parser.cpp
  src/astdump.cpp
  src/checker.cpp
  src/codegen.cpp
  src/elf.cpp
  src/incremental.cpp
  src/project.cpp
)
target_include_directories(larkin_core PUBLIC include)
target_compile_definitions(larkin_core PUBLIC
  LARKIN_CPP_VERSION="${LARKIN_CPP_VERSION}")

add_executable(larkin-cpp src/main.cpp)
target_link_libraries(larkin-cpp PRIVATE larkin_core)

enable_testing()
add_test(NAME cpp_oracle
  COMMAND python3 ${CMAKE_CURRENT_SOURCE_DIR}/../ci/cpp-oracle.py
          --cpp $<TARGET_FILE:larkin-cpp>)
