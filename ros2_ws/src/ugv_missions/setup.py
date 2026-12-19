from setuptools import find_packages, setup
import os
from glob import glob
setup(name="ugv_missions", version="0.3.0", packages=find_packages(),
      data_files=[("share/ament_index/resource_index/packages", ["resource/ugv_missions"]),
                  ("share/ugv_missions", ["package.xml"]),
                  (os.path.join("share", "ugv_missions", "launch"), glob("launch/*.py")),
                  (os.path.join("share", "ugv_missions", "config"), glob("config/*.yaml"))],
      install_requires=["setuptools"],
      entry_points={"console_scripts": ["mission_node = ugv_missions.mission_node:main"]})
