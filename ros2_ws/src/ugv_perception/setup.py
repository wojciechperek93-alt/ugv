from setuptools import find_packages, setup
import os
from glob import glob
setup(name="ugv_perception", version="0.3.0", packages=find_packages(),
      data_files=[("share/ament_index/resource_index/packages", ["resource/ugv_perception"]),
                  ("share/ugv_perception", ["package.xml"]),
                  (os.path.join("share", "ugv_perception", "launch"), glob("launch/*.py")),
                  (os.path.join("share", "ugv_perception", "config"), glob("config/*.yaml"))],
      install_requires=["setuptools"],
      entry_points={"console_scripts": ["detection_node = ugv_perception.detection_node:main"]})
